#!/usr/bin/env python3
"""SYN-DROME: Validation-selected POI triage batch runner."""
import argparse
import hashlib
import re
import csv
import json
import math
import os
import statistics
import subprocess
import sys
import traceback
from datetime import datetime, timezone
from pathlib import Path

from poi_command import build_command
from poi_job_controller import job_fingerprint
from poi_val_loss_selector import select_epoch

ROOT = Path("/mnt/ssd4t/swupbl")
WORK = ROOT / "experiments/poi-epoch-fix-JyIZ0XLb"
DATASETS = {"cadets": "CADETS_E3", "theia": "THEIA_E3",
            "clearscope": "CLEARSCOPE_E3"}
STRATEGIES = ("binary", "topk", "dynamic")


def now():
    return datetime.now(timezone.utc).isoformat()


def save_new(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)


def get_fingerprints(base):
    state = base / "state.jsonl"
    if not state.is_file():
        raise RuntimeError(f"완료 기록 없음: {state}")
    records = {}
    for line in state.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        r = json.loads(line)
        if r.get("state") == "COMPLETED":
            key = (r.get("strategy"), r.get("seed"))
            records[key] = (r.get("detail") or {}).get("fingerprint")
    return records


def get_mcc(value):
    """Discover MCC in nested metric dictionaries without guessing its value."""
    matches = []
    def walk(obj):
        if isinstance(obj, dict):
            for key, item in obj.items():
                if str(key).lower() == "mcc" and isinstance(item, (int, float)):
                    if math.isfinite(float(item)):
                        matches.append(float(item))
                else:
                    walk(item)
        elif isinstance(obj, (list, tuple)):
            for item in obj:
                walk(item)
    walk(value)
    return matches[0] if len(matches) == 1 else None



def file_sha256(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def validate_replay_report(path, dataset, strategy, seed):
    """Fail closed: existing JSON alone is never sufficient for COMPLETED."""
    path = Path(path)
    if path.is_symlink() or not path.is_file():
        raise RuntimeError("CRITICAL: 완료 보고서 파일 오류")

    report = json.loads(path.read_text(encoding="utf-8"))
    if (
        report.get("dataset") != DATASETS[dataset]
        or report.get("strategy") != strategy
        or type(report.get("seed")) is not int
        or report["seed"] != seed
        or report.get("selection_method") != "MIN_VALIDATION_LOSS"
        or report.get("test_metrics_used_for_selection") is not False
    ):
        raise RuntimeError("CRITICAL: 완료 보고서 설정 불일치")

    epoch = report.get("triage_selected_epoch")
    if type(epoch) is not int or epoch < 0:
        raise RuntimeError("CRITICAL: 완료 Epoch 오류")

    selection_path = (
        WORK / "batch" / dataset / "selections"
        / f"{dataset}_seed{seed}_selection.json"
    )
    if not selection_path.is_file() or selection_path.is_symlink():
        raise RuntimeError("CRITICAL: Epoch 선정 파일 없음")
    selection = json.loads(selection_path.read_text(encoding="utf-8"))
    if (
        selection.get("selected_epoch") != epoch
        or selection.get("selection_method") != "MIN_VALIDATION_LOSS"
        or selection.get("test_metrics_used_for_selection") is not False
        or selection.get("stats_path") != report.get("before_source")
        or selection.get("result_path") != report.get("triage_input_source")
    ):
        raise RuntimeError("CRITICAL: 선정 기록과 실행 결과 불일치")

    source_root = (
        ROOT / "experiments" / "poi" / dataset
        / f"seed_{seed}" / "evaluation"
    ).resolve()

    for field, digest in (
        ("before_source", "before_sha256"),
        ("triage_input_source", "triage_input_sha256"),
    ):
        original = Path(report[field])
        if (
            original.is_symlink()
            or not original.is_file()
            or not original.resolve().is_relative_to(source_root)
            or file_sha256(original) != report.get(digest)
        ):
            raise RuntimeError("CRITICAL: 기존 평가 산출물 무결성 오류")

    output = Path(report.get("triage_output", ""))
    if (
        output.is_symlink()
        or not output.is_file()
        or not output.resolve().is_relative_to(path.parent.resolve())
    ):
        raise RuntimeError("CRITICAL: Triage 결과 산출물 오류")

    for key in ("before", "after"):
        if get_mcc(report.get(key)) is None:
            raise RuntimeError(f"CRITICAL: {key} MCC 누락 또는 비정상")

    if strategy in ("topk", "dynamic"):
        calibration = report.get("calibration")
        if not isinstance(calibration, dict):
            raise RuntimeError("CRITICAL: K·alpha 보정 기록 없음")
        approved = ROOT / "experiments/poi" / dataset / "calibration_approval.json"
        final = ROOT / "experiments/poi" / dataset / "calibration_final.json"
        if any(p.is_symlink() or not p.is_file() for p in (approved, final)):
            raise RuntimeError("CRITICAL: 승인 파일 없음")
        approval = json.loads(approved.read_text())
        if (
            approval.get("approved") is not True
            or approval.get("calibration_sha256") != file_sha256(final)
            or calibration.get("calibration_sha256") != file_sha256(final)
            or calibration.get("k") != approval.get("k")
            or calibration.get("alpha") != approval.get("alpha")
            or calibration.get("calibration_epoch") != approval.get("epoch")
            or calibration.get("evaluation_epoch") != epoch
        ):
            raise RuntimeError("CRITICAL: 보정 승인값 불일치")

    return report


def test_adp_reference(report):
    """Descriptive Test metric only; NEVER used to select Triage epoch."""
    import torch

    source = Path(report["before_source"])
    matches = []
    for path in source.parent.glob("stats_model_epoch_*.pth"):
        match = re.fullmatch(r"stats_model_epoch_(\\d+)\\.pth", path.name)
        if not match or path.is_symlink():
            continue
        stats = torch.load(path, map_location="cpu")
        if not isinstance(stats, dict):
            continue
        adp = stats.get("adp_score")
        discrimination = stats.get("discrimination", float("-inf"))
        if isinstance(adp, (int, float)) and math.isfinite(float(adp)):
            disc = (
                float(discrimination)
                if isinstance(discrimination, (int, float))
                and math.isfinite(float(discrimination))
                else float("-inf")
            )
            matches.append((float(adp), disc, int(match.group(1))))

    if not matches:
        return None, None

    # ADP descending, discrimination descending, epoch ascending.
    winner = min(matches, key=lambda x: (-x[0], -x[1], x[2]))
    return winner[2], winner[0]


def export_results(run_dir):
    rows = []
    for strategy in STRATEGIES:
        for seed in range(5):
            job_dir = run_dir / strategy / f"seed_{seed}"
            report_files = sorted(job_dir.glob("attempt_*/epoch_verified_metrics.json"))
            if not report_files:
                continue
            report = validate_replay_report(
                report_files[-1],
                run_dir.name,
                strategy,
                seed,
            )
            test_epoch, test_adp = test_adp_reference(report)
            before = get_mcc(report.get("before"))
            after = get_mcc(report.get("after"))
            rows.append({
                "dataset": report["dataset"],
                "strategy": strategy,
                "seed": seed,
                "selected_epoch": report["triage_selected_epoch"],
                "validation_loss": report["validation_loss"],
                "test_best_adp_epoch_reference": (
                    test_epoch if test_epoch is not None else ""
                ),
                "test_best_adp_reference": (
                    test_adp if test_adp is not None else ""
                ),
                "before_mcc": before if before is not None else "",
                "after_mcc": after if after is not None else "",
                "delta_mcc": after - before if before is not None and after is not None else "",
                "report_json": str(report_files[-1]),
            })

    fields = ["dataset", "strategy", "seed", "selected_epoch",
              "validation_loss",
              "test_best_adp_epoch_reference",
              "test_best_adp_reference",
              "before_mcc", "after_mcc",
              "delta_mcc", "report_json"]

    with (run_dir / "seed_metrics.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)

    summary = []
    for strategy in STRATEGIES:
        group = [r for r in rows if r["strategy"] == strategy]
        entry = {
            "strategy": strategy,
            "completed_seeds": len(group),
            "status": "COMPLETE_5_OF_5" if len(group) == 5 else "INCOMPLETE",
        }
        for metric in ("before_mcc", "after_mcc", "delta_mcc"):
            values = [float(r[metric]) for r in group if r[metric] != ""]
            entry[f"{metric}_n"] = len(values)
            entry[f"{metric}_mean"] = statistics.mean(values) if values else ""
            entry[f"{metric}_std"] = statistics.stdev(values) if len(values) >= 2 else ""
        summary.append(entry)

    with (run_dir / "metrics_summary.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(summary[0]))
        writer.writeheader()
        writer.writerows(summary)
    return len(rows)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--dataset", choices=DATASETS, required=True)
    p.add_argument("--execute", action="store_true",
                   help="Actually run triage after preflight; default is preflight-only")
    p.add_argument("--smoke", action="store_true",
                   help="Check batch configuration without reading experiment artifacts")
    args = p.parse_args()

    params_file = WORK / "config" / f"{args.dataset}_params.json"
    if not params_file.is_file():
        raise RuntimeError(
            f"실행 파라미터 미검증: {params_file}\n"
            "실제 사용한 설정을 검증한 뒤 JSON 파일을 등록하세요."
        )
    params = json.loads(params_file.read_text(encoding="utf-8"))
    if not all(k in params for k in
               ("lr", "hid", "out_dim", "emb_dim", "time_window", "dropout", "epochs")):
        raise RuntimeError("파라미터 필수 항목 누락")

    base = ROOT / "experiments/poi" / args.dataset
    replay = WORK / "scripts/poi_triage_replay.py"

    if args.smoke:
        for strategy in STRATEGIES:
            for seed in range(5):
                job = dict(dataset=DATASETS[args.dataset], strategy=strategy, seed=seed)
                code, command = build_command(job, params)
                if command[:2] != [f"velox_poi_{strategy}", DATASETS[args.dataset]]:
                    raise RuntimeError(f"명령 생성 오류: {strategy}/{seed}")
        print("[SMOKE PASS] 15개 명령 생성 / 실제 실험 미실행")
        return

    fingerprints = get_fingerprints(base)

    # Any parameter mismatch stops the entire batch BEFORE running triage.
    jobs = []
    for strategy in STRATEGIES:
        for seed in range(5):
            job = dict(dataset=DATASETS[args.dataset], seed=seed, strategy=strategy)
            code, command = build_command(job, params)
            job.update({
                "code_dir": str(code),
                "command": command,
                "artifact_dir": str(base / f"seed_{seed}"),
            })
            actual = fingerprints.get((strategy, seed))
            if not actual or job_fingerprint(job) != actual:
                raise RuntimeError(
                    f"Fingerprint 검증 실패: {strategy} Seed {seed}"
                )
            jobs.append((strategy, seed, command))

    print("[PASS] 전체 15개 기존 실험 Fingerprint 검증", flush=True)

    run_dir = WORK / "batch" / args.dataset
    run_dir.mkdir(parents=True, exist_ok=True)
    selection_dir = run_dir / "selections"
    selection_dir.mkdir(exist_ok=True)
    failed = []

    for strategy, seed, command in jobs:
        name = f"{strategy} Seed {seed}"
        job_dir = run_dir / strategy / f"seed_{seed}"
        job_dir.mkdir(parents=True, exist_ok=True)

        reports = sorted(job_dir.glob("attempt_*/epoch_verified_metrics.json"))
        if reports:
            if len(reports) != 1:
                raise RuntimeError(
                    f"CRITICAL: 완료 결과 중복 / 수동 검토 필요: {name}"
                )
            validate_replay_report(
                reports[0], args.dataset, strategy, seed
            )
            print(f"[SKIP VERIFIED] {name}", flush=True)
            continue

        print(f"\n[START] {name}", flush=True)
        try:
            selection_file = selection_dir / f"{args.dataset}_seed{seed}_selection.json"
            if selection_file.exists():
                selection = json.loads(selection_file.read_text(encoding="utf-8"))
                if (selection.get("dataset") != DATASETS[args.dataset]
                    or selection.get("seed") != seed
                    or selection.get("selection_method") != "MIN_VALIDATION_LOSS"
                    or selection.get("status") != "SELECTED_PENDING_TRIAGE"):
                    raise RuntimeError("기존 Epoch 선택 파일 검증 실패")
            else:
                selection = select_epoch(args.dataset, seed)
                save_new(selection_file, selection)

            command_file = job_dir / "command.json"
            if command_file.exists():
                if json.loads(command_file.read_text(encoding="utf-8")) != command:
                    raise RuntimeError("기존 실행 명령 불일치")
            else:
                save_new(command_file, command)

            attempt = 1
            while (job_dir / f"attempt_{attempt:03d}").exists():
                attempt += 1

            output = job_dir / f"attempt_{attempt:03d}"
            common = [
                sys.executable, str(replay),
                "--dataset", args.dataset,
                "--seed", str(seed),
                "--strategy", strategy,
                "--selection-json", str(selection_file),
                "--command-json", str(command_file),
                "--output-dir", str(output),
            ]

            # Preflight does not create the output directory or execute triage.
            check = subprocess.run(common + ["--preflight"],
                                   capture_output=True, text=True)
            if check.returncode != 0 or "[PREFLIGHT PASS]" not in check.stdout:
                raise RuntimeError(
                    "Preflight 실패:\n" + (check.stdout + check.stderr)[-3000:]
                )
            print(f"[PREFLIGHT PASS] {name}", flush=True)

            if not args.execute:
                continue

            log_file = job_dir / f"attempt_{attempt:03d}.log"
            with log_file.open("x", encoding="utf-8") as log:
                completed = subprocess.run(common, stdout=log, stderr=subprocess.STDOUT)

            report = output / "epoch_verified_metrics.json"
            if completed.returncode != 0 or not report.is_file():
                raise RuntimeError(f"Triage 실패 / 로그: {log_file}")

            validate_replay_report(
                report, args.dataset, strategy, seed
            )
            print(f"[PASS VERIFIED] {name}", flush=True)

        except Exception as exc:
            error_record = {
                "dataset": DATASETS[args.dataset],
                "strategy": strategy,
                "seed": seed,
                "time": now(),
                "severity": (
                    "CRITICAL" if "CRITICAL:" in str(exc)
                    else "JOB_FAILED"
                ),
                "error_type": type(exc).__name__,
                "error": str(exc),
                "traceback": traceback.format_exc(),
            }
            failed.append(error_record)
            with (run_dir / "replay_errors.jsonl").open(
                "a", encoding="utf-8"
            ) as log:
                log.write(
                    json.dumps(error_record, ensure_ascii=False) + "\\n"
                )
            print(f"[FAIL] {name}: {exc}", flush=True)

    if args.execute:
        completed_count = export_results(run_dir)
        print(f"\n완료: {completed_count}/15")
        print("Seed 결과:", run_dir / "seed_metrics.csv")
        print("요약 결과:", run_dir / "metrics_summary.csv")
    else:
        print("\n[PREFLIGHT ONLY] 실제 Triage 실행하지 않음")

    error_path = run_dir / "latest_errors.json"
    error_path.write_text(
        json.dumps(failed, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print("실패:", len(failed))
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
