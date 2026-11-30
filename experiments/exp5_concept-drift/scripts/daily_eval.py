#!/usr/bin/env python3
"""VELOX 시간창별 edge loss를 날짜별로 집계하는 Concept Drift 평가기 (표준 라이브러리 전용).

기준: PIDSMaker 438a05a7c55256f639e5b5945cf4828fe3ee078e
  - inference_loop.py  test_edge_level()      : loss CSV 형식 (loss,srcnode,dstnode,time,edge_type)
  - node_evaluation.py get_node_predictions() : edge loss -> node score, y_hat = score > thr
  - evaluation_utils.py reduce_losses_to_score/_vectorized_node_score : max/mean/percentile 규칙

이 도구가 하지 않는 일 (가이드 1.2): 임계값 재산출, E5 validation 사용, 모델 재학습,
입력 파일 수정, 기존 출력 덮어쓰기.

기존 코드와 달라지는 점 (결과 report.json에도 기록):
  1. 노드 점수를 '전체 test 구간'이 아니라 날짜별로 독립 집계한다.
     같은 노드가 서로 다른 날짜에 각각 다른 점수를 가질 수 있다.
  2. 날짜는 파일명이 아니라 각 이벤트의 time(ns)을 지정 시간대로 변환해 정한다.
     시간창이 날짜 경계를 넘으면 이벤트 단위로 나누고 boundary_files에 보고한다.
  3. tw_with_max_loss, is_seen, kmeans 판정은 산출하지 않는다.
  4. classifier_evaluation()의 eps 보정과 (1,1,1,1) 대체값은 쓰지 않는다.
     분모가 0인 지표는 null로 기록한다.
"""
import argparse
import csv
import json
import math
import os
import sys
from datetime import datetime
from pathlib import Path

try:
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
except ImportError:  # pragma: no cover
    ZoneInfo = None

REQUIRED_COLS = ("loss", "srcnode", "dstnode", "time")
METHODS = ("max_val_loss", "mean_val_loss", "percentile")
DEFAULT_TZ = "US/Eastern"  # config.py의 E3/E5 timezone
NS_PER_MIN = 60 * 10**9
OUT_COLS = [
    "dataset", "date", "original_split", "role", "manifest_status", "eval_status",
    "n_events", "n_nodes", "score_mean", "score_median", "score_p95", "score_p99",
    "score_max", "threshold", "n_alarms", "tp", "fp", "tn", "fn",
    "precision", "recall", "f1", "fpr",
]
MANIFEST_FIELDS = {"dataset", "date", "original_split", "role", "status"}


class EvalError(Exception):
    """입력을 신뢰할 수 없을 때 발생한다. 데이터는 임의로 보정하지 않는다."""


# ---------------------------------------------------------------- 입력 로드
def _load_json(path, what):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except OSError as e:
        raise EvalError(f"{what} 읽기 실패: {e}") from None
    except ValueError as e:
        raise EvalError(f"{what} JSON 형식 오류: {e}") from None


def load_manifest(path, dataset):
    entries = _load_json(path, "manifest")
    if not isinstance(entries, list) or not entries:
        raise EvalError("manifest는 비어 있지 않은 리스트여야 한다")
    seen = set()
    for e in entries:
        if not isinstance(e, dict) or set(e) != MANIFEST_FIELDS:
            raise EvalError(f"manifest 필드 오류: {e!r}")
        if e["dataset"] != dataset:
            raise EvalError(f"manifest dataset={e['dataset']!r} != --dataset {dataset!r}")
        try:
            if datetime.strptime(e["date"], "%Y-%m-%d").strftime("%Y-%m-%d") != e["date"]:
                raise ValueError
        except (TypeError, ValueError):
            raise EvalError(f"manifest 날짜 형식 오류: {e['date']!r}") from None
        if e["date"] in seen:
            raise EvalError(f"manifest 날짜 중복: {e['date']}")
        seen.add(e["date"])
    return sorted(entries, key=lambda e: e["date"])


def load_threshold(path):
    """E3에서 확정된 값을 읽기만 한다. 형식: {"threshold": float, "threshold_method": str, ...}"""
    obj = _load_json(path, "threshold-file")
    if not isinstance(obj, dict) or "threshold" not in obj:
        raise EvalError('threshold-file에는 "threshold" 키가 필요하다')
    thr = obj["threshold"]
    if isinstance(thr, bool) or not isinstance(thr, (int, float)) or not math.isfinite(thr):
        raise EvalError(f"threshold 값이 유한한 숫자가 아니다: {thr!r}")
    method = obj.get("threshold_method", "max_val_loss")
    if method not in METHODS:
        raise EvalError(f"지원하지 않는 threshold_method {method!r}; 지원: {METHODS}")
    return float(thr), method, obj


def load_gt(path, dataset, manifest_dates):
    """GT 형식: {"dataset":..., "malicious_node_ids":[int...], "complete_dates":["YYYY-MM-DD"...]}

    complete_dates에 없는 날짜는 GT 완전성 미확인으로 보고 분류 지표를 보류한다.
    """
    if path is None:
        return None, set()
    obj = _load_json(path, "gt-file")
    if not isinstance(obj, dict):
        raise EvalError("gt-file은 JSON 객체여야 한다")
    if obj.get("dataset") != dataset:
        raise EvalError(f"gt-file dataset={obj.get('dataset')!r} != --dataset {dataset!r}")
    ids = obj.get("malicious_node_ids")
    if not isinstance(ids, list) or any(isinstance(i, bool) or not isinstance(i, int) for i in ids):
        raise EvalError("malicious_node_ids는 정수 리스트여야 한다")
    complete = obj.get("complete_dates", [])
    if not isinstance(complete, list):
        raise EvalError("complete_dates는 리스트여야 한다")
    unknown = sorted(set(complete) - set(manifest_dates))
    if unknown:
        raise EvalError(f"complete_dates에 manifest에 없는 날짜가 있다: {unknown}")
    return set(ids), set(complete)


def list_csv_files(losses_dir):
    root = Path(losses_dir)
    if not root.is_dir():
        raise EvalError(f"losses-dir가 디렉터리가 아니다: {losses_dir}")
    files = []
    for cur, _dirs, names in os.walk(root):
        files.extend(os.path.join(cur, n) for n in names if n.endswith(".csv"))
    files.sort()
    if not files:
        raise EvalError(f"losses-dir에 CSV가 없다: {losses_dir}")
    return files


# ---------------------------------------------------------------- 집계
def _make_tz(name):
    if ZoneInfo is None:
        raise EvalError("zoneinfo를 사용할 수 없다 (Python 3.9+ 필요)")
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, KeyError):
        raise EvalError(f"시간대를 찾을 수 없다: {name}") from None


def aggregate(files, tz, manifest_dates, method, use_dst):
    """날짜 -> {"n_events", "nodes": {node: max loss | [losses]}} 를 만든다.

    다른 날짜의 이벤트는 절대 섞지 않는다. manifest에 없는 날짜의 이벤트는 집계하지 않고 센다.
    """
    per_date = {}
    out_of_manifest = {}
    boundary_files = []
    day_cache = {}
    keep_all = method != "max_val_loss"
    n_rows = 0

    for path in files:
        file_dates = {}
        with open(path, newline="", encoding="utf-8") as f:
            reader = csv.reader(f)
            try:
                header = next(reader)
            except StopIteration:
                raise EvalError(f"빈 CSV: {path}") from None
            missing = [c for c in REQUIRED_COLS if c not in header]
            if missing:
                raise EvalError(f"{path}: 필수 컬럼 누락 {missing}")
            i_loss, i_src, i_dst, i_time = (header.index(c) for c in REQUIRED_COLS)
            for lineno, row in enumerate(reader, start=2):
                if not row:
                    continue
                try:
                    loss = float(row[i_loss])
                    t = int(row[i_time])
                    src = int(row[i_src])
                    dst = int(row[i_dst])
                except (ValueError, IndexError):
                    raise EvalError(f"{path}:{lineno}: 숫자로 읽을 수 없는 행 {row!r}") from None
                if not math.isfinite(loss):
                    raise EvalError(f"{path}:{lineno}: loss가 유한하지 않다 ({row[i_loss]})")
                if t < 0:
                    raise EvalError(f"{path}:{lineno}: time이 음수다")
                n_rows += 1
                minute = t // NS_PER_MIN  # DST 전환은 정시라 분 단위 캐시로 충분
                day = day_cache.get(minute)
                if day is None:
                    day = datetime.fromtimestamp(minute * 60, tz).strftime("%Y-%m-%d")
                    day_cache[minute] = day
                file_dates[day] = file_dates.get(day, 0) + 1
                if day not in manifest_dates:
                    out_of_manifest[day] = out_of_manifest.get(day, 0) + 1
                    continue
                bucket = per_date.setdefault(day, {"n_events": 0, "nodes": {}})
                bucket["n_events"] += 1
                nodes = bucket["nodes"]
                for node in ((src, dst) if use_dst else (src,)):
                    if keep_all:
                        nodes.setdefault(node, []).append(loss)
                    elif node not in nodes or loss > nodes[node]:
                        nodes[node] = loss
        if len(file_dates) > 1:
            boundary_files.append({"file": path, "events_per_date": dict(sorted(file_dates.items()))})
    return per_date, out_of_manifest, boundary_files, n_rows


def percentile(sorted_vals, q):
    """numpy 기본(linear) 보간과 동일."""
    if not sorted_vals:
        return None
    pos = (len(sorted_vals) - 1) * q
    lo = math.floor(pos)
    hi = min(lo + 1, len(sorted_vals) - 1)
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (pos - lo)


def node_scores(nodes, method):
    if method == "max_val_loss":
        return dict(nodes)
    if method == "mean_val_loss":
        return {n: sum(v) / len(v) for n, v in nodes.items()}
    return {n: percentile(sorted(v), 0.95) for n, v in nodes.items()}


def ratio(num, den):
    return None if den == 0 else num / den


def build_row(entry, bucket, thr, method, gt_nodes, gt_complete):
    row = {c: None for c in OUT_COLS}
    row.update(dataset=entry["dataset"], date=entry["date"], original_split=entry["original_split"],
               role=entry["role"], manifest_status=entry["status"], threshold=thr,
               n_events=0, n_nodes=0, n_alarms=0)
    scores = {}
    if bucket:
        row["n_events"] = bucket["n_events"]
        scores = node_scores(bucket["nodes"], method)
    row["n_nodes"] = len(scores)

    if scores:
        vals = sorted(scores.values())
        row.update(score_mean=sum(vals) / len(vals), score_median=percentile(vals, 0.5),
                   score_p95=percentile(vals, 0.95), score_p99=percentile(vals, 0.99),
                   score_max=vals[-1])
        alarmed = {n for n, s in scores.items() if s > thr}  # 기존 코드와 동일하게 strict >
        row["n_alarms"] = len(alarmed)

    if entry["status"] in ("missing", "failed"):
        row["eval_status"] = f"held_data_{entry['status']}"
    elif not scores:
        row["eval_status"] = "no_data"
    elif gt_nodes is None or entry["date"] not in gt_complete:
        row["eval_status"] = "held_gt_incomplete"
    else:
        row["eval_status"] = "evaluated"
        tp = sum(1 for n in alarmed if n in gt_nodes)
        fp = len(alarmed) - tp
        pos = sum(1 for n in scores if n in gt_nodes)
        fn = pos - tp
        tn = len(scores) - pos - fp
        precision, recall, fpr = ratio(tp, tp + fp), ratio(tp, tp + fn), ratio(fp, fp + tn)
        f1 = None
        if precision is not None and recall is not None and (precision + recall) > 0:
            f1 = 2 * precision * recall / (precision + recall)
        row.update(tp=tp, fp=fp, tn=tn, fn=fn, precision=precision, recall=recall, f1=f1, fpr=fpr)
    return row


def fmt(v):
    if v is None:
        return "null"
    return repr(v) if isinstance(v, float) else str(v)


# ---------------------------------------------------------------- 실행
def run(args):
    manifest = load_manifest(args.manifest, args.dataset)
    thr, method, thr_obj = load_threshold(args.threshold_file)
    eval_entries = [e for e in manifest if e["role"] == "evaluation"]
    eval_dates = {e["date"] for e in eval_entries}
    gt_nodes, gt_complete = load_gt(args.gt_file, args.dataset, [e["date"] for e in manifest])
    tz = _make_tz(args.timezone)

    out = Path(args.output)
    report_path = out.with_name(out.stem + "_report.json")
    for p in (out, report_path):  # 덮어쓰기 금지
        if p.exists():
            raise EvalError(f"{p} already exists")

    files = list_csv_files(args.losses_dir)
    per_date, oom, boundary, n_rows = aggregate(files, tz, eval_dates, method, args.use_dst_node_loss)
    rows = [build_row(e, per_date.get(e["date"]), thr, method, gt_nodes, gt_complete)
            for e in eval_entries]

    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("x", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(OUT_COLS)
        for r in rows:
            w.writerow([fmt(r[c]) for c in OUT_COLS])
    report = {
        "dataset": args.dataset,
        "threshold_used": thr, "threshold_method": method, "threshold_file_content": thr_obj,
        "threshold_recomputed": False, "retrained": False,
        "timezone": args.timezone, "use_dst_node_loss": args.use_dst_node_loss,
        "n_csv_files": len(files), "n_event_rows": n_rows,
        "boundary_files": boundary,
        "events_outside_manifest_evaluation_dates": dict(sorted(oom.items())),
        "skipped_manifest_dates": [{"date": e["date"], "role": e["role"]}
                                   for e in manifest if e["role"] != "evaluation"],
        "gt_file": args.gt_file, "gt_complete_dates": sorted(gt_complete),
        "differences_from_pidsmaker": [
            "node score is aggregated per date, not over the whole test split",
            "date is assigned per event from time(ns) in the given timezone; windows crossing midnight are split",
            "tw_with_max_loss / is_seen / kmeans are not produced",
            "no eps smoothing or (1,1,1,1) placeholder; undefined metrics are null",
        ],
    }
    with report_path.open("x", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
        f.write("\n")
    held = sum(1 for r in rows if r["eval_status"] != "evaluated")
    print(f"OK {args.dataset}: {len(rows)} dates ({held} held/no_data), "
          f"{n_rows} events, {len(boundary)} boundary windows -> {out}")
    if boundary:
        print(f"WARNING: {len(boundary)} windows cross a date boundary; see {report_path}")
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--dataset", required=True)
    p.add_argument("--manifest", required=True)
    p.add_argument("--losses-dir", required=True)
    p.add_argument("--threshold-file", required=True)
    p.add_argument("--output", required=True)
    # 선택 인자 (가이드 CLI 5개 외 확장. 없으면 모든 날짜가 평가 보류가 된다)
    p.add_argument("--gt-file", default=None, help="검증된 GT JSON (malicious_node_ids, complete_dates)")
    p.add_argument("--timezone", default=DEFAULT_TZ)
    p.add_argument("--use-dst-node-loss", action="store_true",
                   help="dst 노드에도 edge loss를 귀속 (config의 use_dst_node_loss와 동일하게 맞출 것)")
    args = p.parse_args(argv)
    try:
        return run(args)
    except EvalError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
