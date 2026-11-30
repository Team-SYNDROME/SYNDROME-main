"""POI seed, strategy, and dataset execution-time records."""

import json
import math
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path

SEEDS = set(range(5))
STRATEGIES = ("binary", "topk", "dynamic")


def record_seed(path, dataset, strategy, seed,
                training_evaluation_seconds, triage_seconds):
    if strategy not in STRATEGIES or type(seed) is not int or seed not in SEEDS:
        raise ValueError("Invalid strategy or seed")

    for value in (training_evaluation_seconds, triage_seconds):
        if not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
            raise ValueError("Invalid duration")

    path = Path(path)
    if not path.parent.is_dir() or path.is_symlink():
        raise RuntimeError("Invalid timing path")

    total = training_evaluation_seconds + triage_seconds

    record = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "dataset": dataset,
        "strategy": strategy,
        "seed": seed,
        "training_evaluation_seconds": round(training_evaluation_seconds, 3),
        "triage_seconds": round(triage_seconds, 3),
        "total_seconds": round(total, 3),
    }

    fd = os.open(
        str(path),
        os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW,
        0o600,
    )
    with os.fdopen(fd, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")
        f.flush()
        os.fsync(f.fileno())

    print(
        f"[TIME] {dataset} {strategy} Seed {seed}: "
        f"{total:.2f}초 "
        f"(VELOX={training_evaluation_seconds:.2f}초, "
        f"Triage={triage_seconds:.2f}초)",
        flush=True,
    )
    return record


def summarize(path, dataset):
    path = Path(path)
    records = {}

    with path.open(encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            row = json.loads(line)
            if row["dataset"] != dataset:
                raise ValueError("Dataset mismatch")

            key = (row["strategy"], row["seed"])
            if key in records:
                raise RuntimeError(f"Duplicate timing record: {key}")
            records[key] = row

    expected = {
        (strategy, seed)
        for strategy in STRATEGIES
        for seed in SEEDS
    }
    if set(records) != expected:
        raise RuntimeError("15개 Seed·전략 기록이 모두 필요합니다.")

    summary = {"dataset": dataset, "strategies": {}}

    for strategy in STRATEGIES:
        rows = [records[(strategy, seed)] for seed in SEEDS]
        total = sum(r["total_seconds"] for r in rows)
        triage = sum(r["triage_seconds"] for r in rows)
        upstream = sum(r["training_evaluation_seconds"] for r in rows)

        summary["strategies"][strategy] = {
            "total_seconds": round(total, 3),
            "training_evaluation_seconds": round(upstream, 3),
            "triage_seconds": round(triage, 3),
        }
        print(f"[TYPE TOTAL] {strategy}: {total:.2f}초")

    dataset_total = sum(
        row["total_seconds"] for row in records.values()
    )
    summary["dataset_total_seconds"] = round(dataset_total, 3)

    print(f"[DATASET TOTAL] {dataset}: {dataset_total:.2f}초")

    output = path.with_name("timing_summary.json")
    if output.is_symlink():
        raise RuntimeError("Summary symlink rejected")

    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8",
        dir=output.parent, delete=False,
    ) as f:
        temporary = Path(f.name)
        json.dump(summary, f, ensure_ascii=False, indent=2)
        f.write("\n")
        f.flush()
        os.fsync(f.fileno())

    os.replace(temporary, output)
    return summary


def summarize_strategy(path, dataset, strategy):
    """Summarize a strategy only after all five seeds are recorded."""
    if strategy not in STRATEGIES:
        raise ValueError("Invalid strategy")

    path = Path(path)
    if not path.is_file() or path.is_symlink():
        raise RuntimeError("Invalid timing file")

    records = {}

    with path.open(encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue

            row = json.loads(line)

            if row["dataset"] != dataset:
                raise ValueError("Dataset mismatch")

            if row["strategy"] != strategy:
                continue

            seed = row["seed"]
            if type(seed) is not int or seed not in SEEDS:
                raise ValueError("Invalid seed")

            if seed in records:
                raise RuntimeError(
                    f"Duplicate timing record: {strategy} Seed {seed}"
                )

            records[seed] = row

    if set(records) != SEEDS:
        missing = sorted(SEEDS - set(records))
        print(
            f"[TYPE PENDING] {strategy}: "
            f"미완료 Seed {missing}",
            flush=True,
        )
        return None

    total = sum(
        records[seed]["total_seconds"]
        for seed in sorted(SEEDS)
    )

    upstream = sum(
        records[seed]["training_evaluation_seconds"]
        for seed in sorted(SEEDS)
    )

    triage = sum(
        records[seed]["triage_seconds"]
        for seed in sorted(SEEDS)
    )

    summary = {
        "dataset": dataset,
        "strategy": strategy,
        "completed_seeds": sorted(SEEDS),
        "total_seconds": round(total, 3),
        "training_evaluation_seconds": round(upstream, 3),
        "triage_seconds": round(triage, 3),
    }

    output = path.with_name(f"timing_{strategy}_summary.json")

    if output.is_symlink():
        raise RuntimeError("Summary symlink rejected")

    temporary = None

    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=output.parent,
            prefix=".timing-",
            suffix=".tmp",
            delete=False,
        ) as f:
            temporary = Path(f.name)
            json.dump(summary, f, ensure_ascii=False, indent=2)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())

        os.replace(temporary, output)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)

    print(
        f"[TYPE TOTAL] {dataset} {strategy}: "
        f"{total:.2f}초 "
        f"(VELOX={upstream:.2f}초, Triage={triage:.2f}초)",
        flush=True,
    )

    return summary


def record_verified_job(path, job, result):
    """Record verified wall-clock duration without inventing phase times."""
    if result.get("status") != "COMPLETED":
        raise ValueError("완료된 작업만 시간 기록 가능")

    run = result.get("result", {})
    duration = run.get("duration_seconds")

    if (
        isinstance(duration, bool)
        or not isinstance(duration, (int, float))
        or not math.isfinite(duration)
        or duration < 0
    ):
        raise ValueError("실행시간 측정값 오류")

    path = Path(path)
    if not path.parent.is_dir() or path.is_symlink():
        raise RuntimeError("실행시간 기록 경로 오류")

    record = {
        "dataset": job["dataset"],
        "strategy": job["strategy"],
        "seed": job["seed"],
        "duration_seconds": duration,
        "duration_type": "wall_clock",
        "training_evaluation_seconds": None,
        "triage_seconds": None,
    }

    key = (
        record["dataset"],
        record["strategy"],
        record["seed"],
    )

    if path.exists():
        with path.open(encoding="utf-8") as file:
            for line in file:
                if not line.strip():
                    continue

                previous = json.loads(line)
                previous_key = (
                    previous["dataset"],
                    previous["strategy"],
                    previous["seed"],
                )

                if previous_key == key:
                    raise RuntimeError(
                        "CRITICAL: 실행시간 중복 기록 차단"
                    )

    fd = os.open(
        str(path),
        os.O_WRONLY | os.O_CREAT |
        os.O_APPEND | os.O_NOFOLLOW,
        0o600,
    )

    with os.fdopen(fd, "a", encoding="utf-8") as file:
        file.write(
            json.dumps(record, ensure_ascii=False) + "\n"
        )
        file.flush()
        os.fsync(file.fileno())

    print(
        f"[TIME] {job['dataset']} "
        f"{job['strategy']} Seed {job['seed']}: "
        f"{duration:.2f}초",
        flush=True,
    )

    return record
