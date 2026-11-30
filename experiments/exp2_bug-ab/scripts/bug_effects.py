#!/usr/bin/env python3
"""Paired-seed Bug A/B factorial effect analysis."""

import math
import statistics

CONDITIONS = ("A0B0", "A1B0", "A0B1", "A1B1")

EFFECTS = {
    "bug_a_at_b0": {"A1B0": 1, "A0B0": -1},
    "bug_b_at_a0": {"A0B1": 1, "A0B0": -1},
    "bug_a_at_b1": {"A1B1": 1, "A0B1": -1},
    "bug_b_at_a1": {"A1B1": 1, "A1B0": -1},
    "both_vs_baseline": {"A1B1": 1, "A0B0": -1},
    "interaction_ab": {
        "A1B1": 1, "A1B0": -1,
        "A0B1": -1, "A0B0": 1,
    },
}

METRICS = (
    "adp_score", "mcc", "fscore", "fp", "fpr",
    "tracing_precision", "tracing_recall",
    "tracing_fscore", "tracing_mcc", "tracing_fp",
)


def calculate_effects(condition_to_seeds):
    if set(condition_to_seeds) != set(CONDITIONS):
        raise ValueError("JOB_FAILED: A0B0~A1B1 조건 불완전")

    metadata = set()

    for condition in CONDITIONS:
        seeds = condition_to_seeds[condition]
        if set(seeds) != set(range(5)):
            raise ValueError(
                f"JOB_FAILED: {condition} Seed 0~4 불완전"
            )

        for seed in range(5):
            row = seeds[seed]
            metadata.add((
                row["dataset"], row["revision"]
            ))

            for metric in METRICS:
                value = row.get(metric)
                if isinstance(value, bool):
                    raise ValueError(f"잘못된 지표: {metric}")
                try:
                    number = float(value)
                except (TypeError, ValueError) as exc:
                    raise ValueError(
                        f"JOB_FAILED: 지표 누락: {metric}"
                    ) from exc
                if not math.isfinite(number):
                    raise ValueError(
                        f"JOB_FAILED: 비정상 지표: {metric}"
                    )

    if len(metadata) != 1:
        raise ValueError(
            "JOB_FAILED: 데이터셋 또는 코드 버전 불일치"
        )

    dataset, revision = next(iter(metadata))
    results = []

    for effect_name, weights in EFFECTS.items():
        for metric in METRICS:
            differences = [
                sum(
                    weight * float(
                        condition_to_seeds[condition][seed][metric]
                    )
                    for condition, weight in weights.items()
                )
                for seed in range(5)
            ]

            results.append({
                "dataset": dataset,
                "revision": revision,
                "effect": effect_name,
                "metric": metric,
                "n": 5,
                "mean_delta": statistics.mean(differences),
                "std_delta": statistics.stdev(differences),
                "min_delta": min(differences),
                "max_delta": max(differences),
                "paired_deltas": differences,
            })

    return results
