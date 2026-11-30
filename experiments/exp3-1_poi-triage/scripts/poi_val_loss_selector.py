#!/usr/bin/env python3
"""Select a POI triage epoch using validation loss only."""

import argparse
import csv
import json
import math
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path("/mnt/ssd4t/swupbl/experiments/poi")
DATASETS = {
    "cadets": "CADETS_E3",
    "theia": "THEIA_E3",
    "clearscope": "CLEARSCOPE_E3",
}


def select_epoch(dataset, seed):
    name = DATASETS[dataset]
    base = ROOT / dataset / f"seed_{seed}"

    epoch_dirs = sorted(
        (base / "training").glob(
            f"**/{name}/edge_losses/val/model_epoch_*"
        ),
        key=lambda p: int(p.name.rsplit("_", 1)[-1]),
    )

    if not epoch_dirs:
        raise RuntimeError("Validation Epoch 산출물 없음")

    records = []

    for epoch_dir in epoch_dirs:
        epoch = int(epoch_dir.name.rsplit("_", 1)[-1])
        files = sorted(epoch_dir.glob("*.csv"))

        if not files:
            raise RuntimeError(f"CSV 없음: {epoch_dir}")

        count = 0
        total = 0.0

        for file in files:
            with file.open(encoding="utf-8", newline="") as f:
                reader = csv.DictReader(f)

                if "loss" not in (reader.fieldnames or []):
                    raise RuntimeError(f"Loss 컬럼 없음: {file}")

                for row in reader:
                    value = float(row["loss"])

                    if not math.isfinite(value):
                        raise RuntimeError(f"비정상 Loss: {file}")

                    total += value
                    count += 1

        if count == 0:
            raise RuntimeError(f"Validation 이벤트 없음: {epoch_dir}")

        records.append({
            "epoch": epoch,
            "mean_validation_loss": total / count,
            "event_count": count,
            "csv_count": len(files),
            "validation_path": str(epoch_dir),
        })

    # Epoch별 동일한 Validation 표본을 사용했는지 확인
    if len({r["event_count"] for r in records}) != 1:
        raise RuntimeError("Epoch별 Validation 이벤트 수 불일치")

    if len({r["csv_count"] for r in records}) != 1:
        raise RuntimeError("Epoch별 Validation CSV 수 불일치")

    selected = min(
        records,
        key=lambda r: (r["mean_validation_loss"], r["epoch"]),
    )

    evaluation = list(
        (base / "evaluation").glob(
            f"**/{name}/precision_recall_dir"
        )
    )

    if len(evaluation) != 1:
        raise RuntimeError(
            f"Evaluation 경로 수 이상: {len(evaluation)}"
        )

    evaluation_dir = evaluation[0]
    epoch = selected["epoch"]

    stats = evaluation_dir / f"stats_model_epoch_{epoch}.pth"
    result = evaluation_dir / f"result_model_epoch_{epoch}.pth"

    for path in (stats, result):
        if not path.is_file() or path.is_symlink():
            raise RuntimeError(f"평가 산출물 없음: {path}")
        if path.stat().st_size == 0:
            raise RuntimeError(f"빈 평가 산출물: {path}")

    return {
        "dataset": name,
        "seed": seed,
        "selected_epoch": epoch,
        "selection_method": "MIN_VALIDATION_LOSS",
        "selected_validation_loss": selected[
            "mean_validation_loss"
        ],
        "test_metrics_used_for_selection": False,
        "candidate_epochs": records,
        "stats_path": str(stats),
        "result_path": str(result),
        "status": "SELECTED_PENDING_TRIAGE",
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--dataset", choices=DATASETS, required=True
    )
    parser.add_argument(
        "--seed", type=int, choices=range(5), required=True
    )
    parser.add_argument(
        "--output-dir", type=Path, required=True
    )
    args = parser.parse_args()

    result = select_epoch(args.dataset, args.seed)

    # 기존 실험 디렉터리에는 기록하지 않음
    args.output_dir.mkdir(parents=True, exist_ok=True)
    output = args.output_dir / (
        f"{args.dataset}_seed{args.seed}_selection.json"
    )

    # 기존 선정 결과 덮어쓰기 금지
    with output.open("x", encoding="utf-8") as f:
        json.dump(result, f, indent=2, ensure_ascii=False)

    print(
        f"[PASS] {args.dataset} Seed {args.seed}: "
        f"Epoch {result['selected_epoch']}"
    )
    print(
        "Validation Loss:",
        result["selected_validation_loss"]
    )
    print("기록:", output)


if __name__ == "__main__":
    main()
