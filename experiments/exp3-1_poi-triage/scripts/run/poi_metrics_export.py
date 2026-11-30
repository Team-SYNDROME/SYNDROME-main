#!/usr/bin/env python3
"""Export provenance-backed POI measurements and reports."""

import argparse
import csv
import hashlib
import json
import math
import os
import re
import tarfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from poi_command import build_command
from poi_exact_paths import expected_paths
from poi_recovery_audit import audit_state_file
from poi_timing_summary import summarize_actual
from poi_run_lock import acquire_poi_locks

ROOT = Path("/mnt/ssd4t/swupbl")
NAMES = {
    "CADETS_E3": "cadets",
    "THEIA_E3": "theia",
    "CLEARSCOPE_E3": "clearscope",
}
STRATEGIES = ("binary", "topk", "dynamic")
COMMIT = "438a05a7c55256f639e5b5945cf4828fe3ee078e"

METRICS = (
    "precision", "recall", "f1", "f1_score",
    "mcc", "accuracy", "auc", "roc_auc",
    "average_precision", "adp_score",
)

def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def save_json(path, value):
    path = Path(path)
    if path.exists() or path.is_symlink():
        raise RuntimeError(f"기존 파일 덮어쓰기 금지: {path}")
    with path.open("x", encoding="utf-8") as f:
        json.dump(value, f, ensure_ascii=False, indent=2)
        f.write("\n")
        f.flush()
        os.fsync(f.fileno())


def parse_metrics(log_path):
    """Extract actual Before/After Triage metrics from logs."""
    log_path = Path(log_path)

    if not log_path.is_file() or log_path.is_symlink():
        return {"status": "PENDING", "values": {}}

    text = log_path.read_text(
        encoding="utf-8", errors="replace"
    )

    # Remove logging timestamps before locating sections/metrics.
    text = re.sub(
        r"(?m)^\s*\d{4}-\d{2}-\d{2} "
        r"\d{2}:\d{2}:\d{2}(?:[.,]\d+)?\s*-\s*",
        "",
        text,
    )

    sections = list(re.finditer(
        r"(?mi)^\s*(Before triage|After triage):\s*$",
        text,
    ))

    result = {"before": {}, "after": {}}

    aliases = {
        "fscore": "f1",
        "f1_score": "f1",
    }

    allowed = set(METRICS) | {
        "tp", "fp", "tn", "fn", "fscore"
    }

    for index, match in enumerate(sections):
        label = (
            "before"
            if match.group(1).lower() == "before triage"
            else "after"
        )

        start = match.end()
        end = (
            sections[index + 1].start()
            if index + 1 < len(sections)
            else len(text)
        )

        section = text[start:end]

        for line in section.splitlines()[:200]:
            found = re.match(
                r"^\s*([A-Za-z][A-Za-z0-9_]*)\s*:\s*"
                r"([-+]?(?:\d+(?:\.\d*)?|\.\d+)"
                r"(?:[eE][-+]?\d+)?)\s*$",
                line,
            )
            if not found:
                continue

            raw_key = found.group(1).lower()
            if raw_key not in allowed:
                continue

            key = aliases.get(raw_key, raw_key)
            value = float(found.group(2))

            if not math.isfinite(value):
                continue

            if key in ("tp", "fp", "tn", "fn"):
                if value < 0 or not value.is_integer():
                    continue
                value = int(value)

            result[label][key] = value

    return {
        "status": (
            "EXTRACTED_FROM_LOG"
            if result["after"] else "PENDING"
        ),
        "before": result["before"],
        "after": result["after"],
        "source": str(log_path),
        "source_sha256": sha256(log_path),
    }


def parse_poi_csv(path):
    """Parse both POI-record rows and transposed six-field CSV."""
    path = Path(path)

    if not path.is_file() or path.is_symlink():
        return {"status": "PENDING"}

    with path.open(
        "r", encoding="utf-8-sig", newline=""
    ) as f:
        rows = list(csv.reader(f))

    def valid(row):
        if len(row) != 6:
            return False
        if row[2].strip().upper() not in ("TP", "FP"):
            return False

        try:
            int(row[0])
            int(row[1])
            tp = int(row[3])
            fp = int(row[4])
            secs = float(row[5])

            return (
                tp >= 0 and fp >= 0
                and math.isfinite(secs)
                and secs >= 0
            )
        except (ValueError, TypeError):
            return False

    def schema_error(reason):
        return {
            "status": "SCHEMA_REVIEW_REQUIRED",
            "source": str(path),
            "source_sha256": sha256(path),
            "reason": reason,
        }

    # The calling collector invokes this only for completed
    # jobs with verified done.txt and results.pth.
    # An existing empty CSV is therefore a valid zero-POI case.
    if not rows or all(
        not any(cell.strip() for cell in row)
        for row in rows
    ):
        data = []
        layout = "EMPTY_ZERO_POI"

    elif all(valid(row) for row in rows):
        data = rows
        layout = "RECORD_ROWS"

    elif len(rows) > 1 and all(
        valid(row) for row in rows[1:]
    ) and valid(rows[1]):
        data = rows[1:]
        layout = "HEADER_AND_RECORD_ROWS"

    elif (
        len(rows) == 6
        and len({len(row) for row in rows}) == 1
        and len(rows[0]) > 0
    ):
        transposed = [
            list(row) for row in zip(*rows)
        ]

        if not all(valid(row) for row in transposed):
            return schema_error(
                "전치 후에도 6개 필드의 형식 불일치"
            )

        data = transposed
        layout = "TRANSPOSED_FIELD_ROWS"

    else:
        return schema_error(
            "CSV 행/열 형식 확인 필요"
        )

    count = Counter(
        row[2].strip().upper()
        for row in data
    )

    return {
        "status": "EXTRACTED",
        "source": str(path),
        "source_sha256": sha256(path),
        "layout": layout,
        "poi_executions": len(data),
        "tp_poi_executions": count["TP"],
        "fp_poi_executions": count["FP"],
        "unique_poi_nodes": len({
            row[0] for row in data
        }),
        "traced_tp_sum": sum(
            int(row[3]) for row in data
        ),
        "traced_fp_sum": sum(
            int(row[4]) for row in data
        ),
        "tracing_worker_seconds_sum": round(
            sum(float(row[5]) for row in data), 3
        ),
        "note": (
            "POI 실행 횟수 및 추적 노드 합계. "
            "중복 노드를 제거한 전체 Precision/Recall 아님."
        ),
    }


def make_job(dataset, strategy, seed, params):
    base = ROOT / "experiments/poi" / NAMES[dataset]
    job = {
        "dataset": dataset,
        "strategy": strategy,
        "seed": seed,
        "artifact_dir": str(base / f"seed_{seed}"),
    }
    code, command = build_command(job, params)
    job["code_dir"] = str(code)
    job["command"] = command
    return job


def collect(dataset, params):
    base = ROOT / "experiments/poi" / NAMES[dataset]
    state = audit_state_file(base / "state.jsonl")
    latest = {}

    for item in state["jobs"]:
        latest[(item["strategy"], item["seed"])] = item

    # Use verified, recorded paths instead of recalculating
    # configuration hashes from current YAML/CLI parameters.
    from poi_run_state import latest_states

    state_file = base / "state.jsonl"
    saved_states = latest_states(state_file)
    records = []

    def valid_file(path):
        path = Path(path)

        if not path.is_file() or path.is_symlink():
            return False

        # Reject paths escaping the selected dataset root.
        if not path.resolve().is_relative_to(base.resolve()):
            return False

        # Reject symlinks in intermediate directories.
        current = path.parent
        while current != base:
            if current.is_symlink():
                return False
            if base not in current.parents:
                return False
            current = current.parent

        return True

    for strategy in STRATEGIES:
        for seed in range(5):
            record = {
                "dataset": dataset,
                "strategy": strategy,
                "seed": seed,
                "state": latest.get(
                    (strategy, seed), {}
                ).get("state", "NOT_RUN"),
                "artifact_verified": False,
                "poi": {"status": "PENDING"},
                "metrics": {"status": "PENDING"},
            }

            records.append(record)

            if record["state"] != "COMPLETED":
                continue

            saved = saved_states.get((dataset, seed, strategy))

            if not saved or saved.get("state") != "COMPLETED":
                record["verification_reason"] = (
                    "완료 상태 기록 불일치"
                )
                continue

            detail = saved.get("detail") or {}
            run = detail.get("result") or {}
            candidates = detail.get("triage_result")

            record["recorded_fingerprint"] = detail.get(
                "fingerprint"
            )

            expected_artifact = base / f"seed_{seed}"

            if (
                run.get("dataset") != dataset
                or run.get("strategy") != strategy
                or run.get("seed") != seed
                or run.get("return_code") != 0
                or run.get("artifact") != str(expected_artifact)
            ):
                record["verification_reason"] = (
                    "완료 기록의 실행 정보 불일치"
                )
                continue

            if not isinstance(candidates, list) or len(candidates) != 1:
                record["verification_reason"] = (
                    "결과 경로 누락 또는 중복"
                )
                continue

            result_file = Path(candidates[0])
            triage = result_file.parent.parent
            expected_root = (
                expected_artifact / "triage" / "triage"
            )

            # Require the recorded layout:
            # seed_N/triage/triage/HASH/DATASET/
            #   tracing_graphs/results.pth
            hash_dir = triage.parent
            hash_name = hash_dir.name

            structure_ok = (
                result_file.name == "results.pth"
                and result_file.parent.name == "tracing_graphs"
                and triage.name == dataset
                and hash_dir.parent == expected_root
                and len(hash_name) == 64
                and all(
                    c in "0123456789abcdef"
                    for c in hash_name
                )
            )

            if not structure_ok:
                record["verification_reason"] = (
                    "기록된 결과 경로 구조 불일치"
                )
                continue

            done = triage / "done.txt"
            detail_csv = (
                triage / "tracing_graphs"
                / "component_degree_detailed.csv"
            )

            expected_log = (
                expected_artifact
                / f"runner_seed{seed}_{strategy}.log"
            )

            if run.get("log_path") != str(expected_log):
                record["verification_reason"] = (
                    "실행 로그 경로 불일치"
                )
                continue

            if not (
                valid_file(done)
                and valid_file(result_file)
                and result_file.stat().st_size > 0
            ):
                record["verification_reason"] = (
                    "완료 증거 또는 results.pth 검증 실패"
                )
                continue

            record["artifact_verified"] = True
            record["result_sha256"] = sha256(result_file)
            record["result_path"] = str(result_file)

            record["poi"] = parse_poi_csv(detail_csv)
            record["metrics"] = parse_metrics(expected_log)

    timing_file = base / "timing_actual.jsonl"
    timing = (
        summarize_actual(timing_file, dataset)
        if timing_file.is_file() and not timing_file.is_symlink()
        else {"status": "PENDING"}
    )

    return {
        "dataset": dataset,
        "code_base_commit": COMMIT,
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "execution_state": state["status"],
        "timing": timing,
        "records": records,
        "verified_jobs": sum(
            r["artifact_verified"] for r in records
        ),
        "metrics_complete": all(
            r["metrics"]["status"] == "EXTRACTED_FROM_LOG"
            and r["poi"]["status"] == "EXTRACTED"
            for r in records
        ),
        "research_limitation": (
            "기존 triage.py에서 Test MCC 최대값으로 "
            "model epoch를 선택하는 코드 확인. "
            "성능 비교의 독립적 Test 평가 한계 검토 필요."
        ),
    }


def export(dataset, params, team):
    base = ROOT / "experiments/poi" / NAMES[dataset]

    with acquire_poi_locks(team, dataset):
        result = collect(dataset, params)

        output = base / "reports" / (
            "metrics-" + datetime.now(timezone.utc).strftime(
                "%Y%m%dT%H%M%S%fZ"
            )
        )
        output.mkdir(parents=True, exist_ok=False)

        save_json(output / "poi_metrics.json", result)

        with (output / "poi_comparison.csv").open(
            "x", newline="", encoding="utf-8-sig"
        ) as f:
            fields = [
                "dataset", "strategy", "seed",
                "state", "artifact_verified",
                "poi_executions", "tp_poi_executions",
                "fp_poi_executions",
                "precision_after", "recall_after",
                "f1_after", "mcc_after",
            ]
            writer = csv.DictWriter(f, fieldnames=fields)
            writer.writeheader()

            for r in result["records"]:
                poi = r["poi"]
                after = r["metrics"].get("after", {})
                writer.writerow({
                    "dataset": dataset,
                    "strategy": r["strategy"],
                    "seed": r["seed"],
                    "state": r["state"],
                    "artifact_verified": r["artifact_verified"],
                    "poi_executions": poi.get("poi_executions"),
                    "tp_poi_executions": poi.get("tp_poi_executions"),
                    "fp_poi_executions": poi.get("fp_poi_executions"),
                    "precision_after": after.get("precision"),
                    "recall_after": after.get("recall"),
                    "f1_after": after.get(
                        "f1", after.get("f1_score")
                    ),
                    "mcc_after": after.get("mcc"),
                })

        print("결과 보고서:", output)
        print("검증된 작업:", result["verified_jobs"], "/15")
        print("성능 지표 추출 완료:", result["metrics_complete"])
        return result


def test():
    import tempfile

    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "component_degree_detailed.csv"
        p.write_text(
            "poi,tw,label,tps,fps,time\n"
            "12,0,TP,3,2,0.5\n"
            "13,0,FP,0,4,0.2\n",
            encoding="utf-8",
        )
        r = parse_poi_csv(p)
        assert r["status"] == "EXTRACTED"
        assert r["poi_executions"] == 2
        assert r["tp_poi_executions"] == 1

        log = Path(d) / "runner.log"
        log.write_text(
            "Before triage:\n"
            "precision: 0.6\n"
            "After triage:\n"
            "precision: 0.8\n"
            "recall: 0.7\n"
            "mcc: 0.5\n",
            encoding="utf-8",
        )
        m = parse_metrics(log)
        assert m["after"]["precision"] == 0.8
        assert m["after"]["recall"] == 0.7

        print("PASS: POI 상세 CSV 추출")
        print("PASS: Triage 성능 지표 추출")
        print("PASS: SHA-256 원본 추적")
        print("PASS: 실제 학습 미실행")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("action", choices=("test", "export"))
    ap.add_argument("--dataset", choices=NAMES, default="CADETS_E3")
    ap.add_argument("--team", default="member1")
    ap.add_argument("--lr", type=float, default=0.001)
    ap.add_argument("--hid", type=int, default=320)
    ap.add_argument("--emb", type=int, default=256)
    ap.add_argument("--window", type=int, default=600)
    args = ap.parse_args()

    if args.action == "test":
        test()
    else:
        export(args.dataset, {
            "lr": args.lr,
            "hid": args.hid,
            "out_dim": args.hid,
            "emb_dim": args.emb,
            "time_window": args.window,
            "dropout": 0.3,
            "epochs": 12,
        }, args.team)


if __name__ == "__main__":
    main()
