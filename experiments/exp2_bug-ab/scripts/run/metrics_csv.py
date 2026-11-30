#!/usr/bin/env python3
"""Save verified per-seed Bug A/B metrics without overwriting."""

import csv
import math
from pathlib import Path

FIELDS = (
    "dataset", "condition", "seed", "revision",
    "evaluation_epoch", "triage_epoch", "epoch_match",
    "adp_score", "discrimination",
    "precision", "recall", "fscore", "mcc",
    "tp", "fp", "tn", "fn", "fpr",
    "tracing_precision", "tracing_recall",
    "tracing_fscore", "tracing_mcc",
    "tracing_tp", "tracing_fp",
    "tracing_tn", "tracing_fn", "tracing_fpr",
    "peak_ram_bytes", "peak_ram_gib", "ram_samples",
)


def save_seed_metrics(path, job, revision, metrics):
    path = Path(path)

    row = {
        "dataset": job["dataset"],
        "condition": job["condition"],
        "seed": job["seed"],
        "revision": revision,
        **metrics,
    }

    missing = [key for key in FIELDS if key not in row]
    if missing:
        raise ValueError(f"JOB_FAILED: CSV 필수 지표 누락: {missing}")

    for key in FIELDS[7:]:
        value = row[key]
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"JOB_FAILED: 지표 자료형 오류: {key}")
        if not math.isfinite(value):
            raise ValueError(f"JOB_FAILED: 비정상 지표: {key}")

    if path.exists() or path.is_symlink():
        raise FileExistsError(f"CRITICAL: 기존 CSV 덮어쓰기 거부: {path}")

    if not path.parent.is_dir():
        raise FileNotFoundError(f"CSV 저장 디렉터리 없음: {path.parent}")

    with path.open("x", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerow({key: row[key] for key in FIELDS})

    return path


if __name__ == "__main__":
    print("METRICS CSV MODULE READY")
