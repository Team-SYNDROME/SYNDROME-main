#!/usr/bin/env python3
"""Summarize five verified Bug A/B seed CSV files."""

import csv
import math
import statistics
from pathlib import Path

from metrics_csv import FIELDS

METRICS = FIELDS[7:]


def summarize_five_seeds(csv_paths):
    paths = [Path(p) for p in csv_paths]

    if len(paths) != 5 or len(set(paths)) != 5:
        raise ValueError("JOB_FAILED: 서로 다른 Seed CSV 5개 필요")

    rows = []

    for path in paths:
        if not path.is_file() or path.is_symlink():
            raise ValueError(f"JOB_FAILED: 유효하지 않은 CSV: {path}")

        with path.open(newline="", encoding="utf-8") as file:
            records = list(csv.DictReader(file))

        if len(records) != 1:
            raise ValueError(f"JOB_FAILED: CSV 행 수 오류: {path}")

        rows.append(records[0])

    if {int(r["seed"]) for r in rows} != set(range(5)):
        raise ValueError("JOB_FAILED: Seed 0~4 불완전 또는 중복")

    for key in ("dataset", "condition", "revision"):
        if len({r[key] for r in rows}) != 1:
            raise ValueError(f"JOB_FAILED: {key} 불일치")

    summary = []

    for metric in METRICS:
        values = [float(r[metric]) for r in rows]

        if not all(math.isfinite(v) for v in values):
            raise ValueError(f"JOB_FAILED: 비정상 지표 {metric}")

        mean = statistics.mean(values)
        std = statistics.stdev(values)

        summary.append({
            "dataset": rows[0]["dataset"],
            "condition": rows[0]["condition"],
            "revision": rows[0]["revision"],
            "metric": metric,
            "n": 5,
            "mean": mean,
            "std": std,
            "min": min(values),
            "max": max(values),
            "rsd_percent": (
                std / abs(mean) * 100 if mean != 0 else
                (0.0 if std == 0 else None)
            ),
        })

    return summary


def save_summary(path, summary):
    path = Path(path)

    if not summary:
        raise ValueError("JOB_FAILED: 집계 결과 없음")

    fields = (
        "dataset", "condition", "revision", "metric",
        "n", "mean", "std", "min", "max", "rsd_percent",
    )

    if not path.parent.is_dir():
        raise FileNotFoundError(path.parent)

    with path.open("x", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=fields)
        writer.writeheader()
        writer.writerows(summary)

    return path
