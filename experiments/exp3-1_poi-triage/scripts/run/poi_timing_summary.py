"""Summarize verified POI wall-clock execution times."""

import json
import math
import os
import tempfile
from pathlib import Path

STRATEGIES = ("binary", "topk", "dynamic")
SEEDS = set(range(5))


def summarize_actual(path, dataset):
    path = Path(path)

    if not path.is_file() or path.is_symlink():
        raise RuntimeError("실측 실행시간 기록 파일 없음")

    records = {}

    with path.open(encoding="utf-8") as file:
        for line_number, line in enumerate(file, 1):
            if not line.strip():
                continue

            row = json.loads(line)

            if row.get("dataset") != dataset:
                raise RuntimeError(
                    f"데이터셋 불일치: {line_number}행"
                )

            strategy = row.get("strategy")
            seed = row.get("seed")
            duration = row.get("duration_seconds")

            if strategy not in STRATEGIES:
                raise RuntimeError("전략 오류")

            if type(seed) is not int or seed not in SEEDS:
                raise RuntimeError("Seed 오류")

            if (
                isinstance(duration, bool)
                or not isinstance(duration, (int, float))
                or not math.isfinite(duration)
                or duration < 0
            ):
                raise RuntimeError("실행시간 오류")

            if row.get("duration_type") != "wall_clock":
                raise RuntimeError("실행시간 측정 방식 오류")

            key = (strategy, seed)

            if key in records:
                raise RuntimeError(
                    f"중복 기록: {strategy} Seed {seed}"
                )

            records[key] = float(duration)

    summary = {
        "dataset": dataset,
        "duration_type": "wall_clock",
        "strategies": {},
    }

    for strategy in STRATEGIES:
        seeds = {
            seed: records[(strategy, seed)]
            for seed in range(5)
            if (strategy, seed) in records
        }

        completed = len(seeds) == 5

        summary["strategies"][strategy] = {
            "completed_seeds": sorted(seeds),
            "seed_seconds": {
                str(seed): round(value, 3)
                for seed, value in sorted(seeds.items())
            },
            "total_seconds": (
                round(sum(seeds.values()), 3)
                if completed else None
            ),
            "status": "COMPLETED" if completed else "PENDING",
        }

        if completed:
            print(
                f"[TYPE TOTAL] {dataset} {strategy}: "
                f"{sum(seeds.values()):.2f}초"
            )
        else:
            print(
                f"[TYPE PENDING] {strategy}: "
                f"{len(seeds)}/5 Seeds"
            )

    all_completed = all(
        row["status"] == "COMPLETED"
        for row in summary["strategies"].values()
    )

    summary["status"] = (
        "COMPLETED" if all_completed else "PARTIAL"
    )

    summary["dataset_total_seconds"] = (
        round(sum(records.values()), 3)
        if all_completed else None
    )

    if all_completed:
        print(
            f"[DATASET TOTAL] {dataset}: "
            f"{summary['dataset_total_seconds']:.2f}초"
        )

    output = path.with_name("timing_actual_summary.json")

    if output.is_symlink():
        raise RuntimeError("요약 파일 심볼릭 링크 거부")

    temporary = None

    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=output.parent,
            prefix=".poi-timing-",
            suffix=".tmp",
            delete=False,
        ) as file:
            temporary = Path(file.name)
            json.dump(
                summary, file,
                ensure_ascii=False,
                indent=2,
            )
            file.write("\n")
            file.flush()
            os.fsync(file.fileno())

        os.replace(temporary, output)

    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)

    return summary
