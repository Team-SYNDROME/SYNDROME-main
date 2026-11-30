#!/usr/bin/env python3
"""CADETS E3 Validation-only, five-seed POI calibration."""

import argparse
import hashlib
import json
import re
from pathlib import Path
from statistics import median

from poi_calibration import RATIOS, analyze
from poi_dataset_scope import DATASETS

EXPECTED_SEEDS = set(range(5))


def check_val_dir(raw_path, dataset):
    if dataset not in DATASETS:
        raise ValueError("Invalid dataset")
    path = Path(raw_path).resolve(strict=True)

    if not path.is_dir():
        raise ValueError(f"디렉터리가 아닙니다: {path}")

    parts = path.parts
    expected = (dataset, "edge_losses", "val")

    if tuple(parts[-4:-1]) != expected:
        raise ValueError(
            f"{dataset} Validation 경로가 아닙니다: {path}"
        )

    if not re.fullmatch(r"model_epoch_\d+", path.name):
        raise ValueError(f"모델 epoch 경로 오류: {path}")

    files = sorted(path.glob("*.csv"))
    if not files:
        raise ValueError(f"Validation CSV 없음: {path}")

    return path, files


def digest_files(files):
    digest = hashlib.sha256()

    for file in files:
        if not file.is_file() or file.is_symlink():
            raise ValueError(f"파일 형식 오류: {file}")

        digest.update(file.name.encode("utf-8"))
        digest.update(b"\0")

        with file.open("rb") as stream:
            for chunk in iter(
                lambda: stream.read(1024 * 1024), b""
            ):
                digest.update(chunk)

    return digest.hexdigest()


def calibrate(seed_dirs, dataset):
    if dataset not in DATASETS:
        raise ValueError("Invalid dataset")
    if set(seed_dirs) != EXPECTED_SEEDS:
        raise ValueError("Seed 0~4가 모두 필요합니다.")

    results = {}
    used_paths = set()
    epochs = set()

    for seed in sorted(seed_dirs):
        path, files = check_val_dir(seed_dirs[seed], dataset)

        if path in used_paths:
            raise ValueError("동일 Validation 경로 중복")
        used_paths.add(path)

        epochs.add(path.name)
        result = analyze(path)

        results[seed] = {
            "validation_dir": str(path),
            "validation_csv_count": len(files),
            "validation_sha256": digest_files(files),
            "windows": result["windows"],
            "nonempty_windows": result["nonempty_windows"],
            "candidate_summary": result["candidate_summary"],
        }

        print(
            f"Seed {seed}: "
            f"{result['nonempty_windows']} windows, "
            f"{len(files)} CSV 확인"
        )

    if len(epochs) != 1:
        raise ValueError(
            "Seed별 model_epoch가 다릅니다. "
            "epoch 선정 기준을 확인해야 합니다."
        )

    summary = []

    for ratio in RATIOS:
        rows = []

        for seed in sorted(results):
            candidates = results[seed]["candidate_summary"]
            matching = [
                row for row in candidates
                if row["ratio"] == ratio
            ]

            if len(matching) != 1:
                raise ValueError("후보 비율 매칭 오류")

            rows.append(matching[0])

        alphas = [row["median_alpha"] for row in rows]

        summary.append({
            "ratio": ratio,
            "ratio_percent": ratio * 100,
            "five_seed_median_gap": float(median(
                row["median_gap"] for row in rows
            )),
            "five_seed_median_k": int(median(
                row["median_k"] for row in rows
            )),
            "five_seed_median_alpha": (
                float(median(alphas))
                if all(alpha is not None for alpha in alphas)
                else None
            ),
            "seed_details": {
                str(seed): rows[seed]
                for seed in sorted(results)
            },
        })

    eligible = [
        row for row in summary
        if row["five_seed_median_alpha"] is not None
        and row["five_seed_median_k"] >= 1
    ]

    if not eligible:
        raise ValueError("유효한 K·alpha 후보 없음")

    selected = min(
        eligible,
        key=lambda row: (
            -row["five_seed_median_gap"],
            row["ratio"],
        ),
    )

    return {
        "status": "CALIBRATED_PENDING_REVIEW",
        "dataset": dataset,
        "source_split": "validation",
        "method": "five_seed_median_score_gap",
        "candidate_ratios": list(RATIOS),
        "selected_ratio": selected["ratio"],
        "k": selected["five_seed_median_k"],
        "alpha": selected["five_seed_median_alpha"],
        "candidate_summary": summary,
        "seeds": {
            str(seed): results[seed]
            for seed in sorted(results)
        },
        "limitations": [
            "Attack labels and Test data are not used.",
            "Seed identity is supplied by the operator and must be verified.",
            "Score-gap calibration does not optimize detection accuracy.",
            "POI scores are computed offline using validation windows.",
        ],
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dataset", choices=tuple(DATASETS), required=True)
    parser.add_argument(
        "--seed-dir",
        action="append",
        required=True,
        metavar="SEED=PATH",
        help="Seed 0~4의 CADETS Validation 경로",
    )
    parser.add_argument(
        "--output",
        required=True,
        type=Path,
    )
    args = parser.parse_args()

    seed_dirs = {}

    for entry in args.seed_dir:
        seed_text, sep, path = entry.partition("=")

        if not sep or not seed_text.isdigit() or not path:
            parser.error(f"잘못된 입력: {entry}")

        seed = int(seed_text)
        if seed in seed_dirs:
            parser.error(f"Seed 중복: {seed}")

        seed_dirs[seed] = path

    result = calibrate(seed_dirs, args.dataset)

    print("\n===== 5-Seed 후보 비교 =====")
    for row in result["candidate_summary"]:
        print(
            f"{row['ratio_percent']:.1f}% | "
            f"K={row['five_seed_median_k']} | "
            f"gap={row['five_seed_median_gap']:.6f} | "
            f"alpha={row['five_seed_median_alpha']}"
        )

    print("\n선정 비율:", result["selected_ratio"])
    print("공통 K:", result["k"])
    print("공통 alpha:", result["alpha"])
    print("상태:", result["status"])

    output = args.output
    if output.exists() or output.is_symlink():
        raise FileExistsError(
            f"기존 결과 덮어쓰기 금지: {output}"
        )

    if not output.parent.is_dir():
        raise FileNotFoundError(
            f"결과 디렉터리 없음: {output.parent}"
        )

    with output.open("x", encoding="utf-8") as file:
        json.dump(result, file, ensure_ascii=False, indent=2)
        file.write("\n")

    print("결과 저장:", output)


if __name__ == "__main__":
    main()
