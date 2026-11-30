#!/usr/bin/env python3
"""Export paired Bug A/B effect results to CSV."""

import csv
import json
import math
from pathlib import Path

FIELDS = (
    "dataset",
    "revision",
    "effect",
    "metric",
    "n",
    "mean_delta",
    "std_delta",
    "min_delta",
    "max_delta",
    "paired_deltas",
)


def save_effects_csv(path, effects):
    path = Path(path)

    if not effects:
        raise ValueError("JOB_FAILED: 버그 효과 분석 결과 없음")

    rows = []
    seen = set()

    for effect in effects:
        missing = [key for key in FIELDS if key not in effect]
        if missing:
            raise ValueError(f"JOB_FAILED: 필수 항목 누락: {missing}")

        identity = (effect["effect"], effect["metric"])

        if identity in seen:
            raise ValueError(f"JOB_FAILED: 중복 효과: {identity}")

        seen.add(identity)

        deltas = effect["paired_deltas"]

        if (
            effect["n"] != 5
            or not isinstance(deltas, list)
            or len(deltas) != 5
        ):
            raise ValueError("JOB_FAILED: 대응 Seed 5개 필요")

        numeric_keys = (
            "mean_delta",
            "std_delta",
            "min_delta",
            "max_delta",
        )

        for key in numeric_keys:
            value = effect[key]
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
            ):
                raise ValueError(f"JOB_FAILED: 비정상 값: {key}")

        for delta in deltas:
            if (
                isinstance(delta, bool)
                or not isinstance(delta, (int, float))
                or not math.isfinite(delta)
            ):
                raise ValueError("JOB_FAILED: 비정상 Seed 차이")

        row = {
            key: effect[key]
            for key in FIELDS
            if key != "paired_deltas"
        }
        row["paired_deltas"] = json.dumps(deltas)
        rows.append(row)

    if not path.parent.is_dir():
        raise FileNotFoundError(path.parent)

    if path.exists() or path.is_symlink():
        raise FileExistsError(
            f"CRITICAL: 기존 분석 CSV 덮어쓰기 거부: {path}"
        )

    with path.open("x", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)

    return path
