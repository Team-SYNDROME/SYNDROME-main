"""Prepare reproducible CADETS validation epoch review."""

import hashlib
import json
import os
import re
import tempfile
from pathlib import Path
from poi_dataset_scope import name_for_root, root_for_dataset, DATASETS

ROOT = Path("/mnt/ssd4t/swupbl/experiments/poi/cadets")
PATTERN = re.compile(r"model_epoch_(\d+)")


def sha256_file(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def build_epoch_review(root=ROOT):
    root = Path(root)
    dataset = name_for_root(root)
    seeds = {}
    candidate_sets = []

    for seed in range(5):
        artifact = root / f"seed_{seed}"
        if not artifact.is_dir() or artifact.is_symlink():
            raise RuntimeError(
                f"VALIDATION_PENDING: Seed {seed} 산출물 없음"
            )

        epochs = {}

        for directory in artifact.glob(
            f"training/**/{dataset}/edge_losses/val/model_epoch_*"
        ):
            match = PATTERN.fullmatch(directory.name)
            if not match or not directory.is_dir() or directory.is_symlink():
                continue

            epoch = int(match.group(1))
            files = sorted(directory.glob("*.csv"))

            if not files or any(
                not f.is_file() or f.is_symlink()
                for f in files
            ):
                continue

            if epoch in epochs:
                raise RuntimeError(
                    f"VALIDATION_REVIEW_REQUIRED: "
                    f"Seed {seed} epoch {epoch} 중복 경로"
                )

            epochs[epoch] = {
                "path": str(directory),
                "files": [
                    {
                        "name": f.name,
                        "sha256": sha256_file(f),
                        "bytes": f.stat().st_size,
                    }
                    for f in files
                ],
            }

        if not epochs:
            raise RuntimeError(
                f"VALIDATION_PENDING: Seed {seed} Validation CSV 없음"
            )

        seeds[str(seed)] = {
            str(k): v for k, v in sorted(epochs.items())
        }
        candidate_sets.append(set(epochs))

    common = sorted(set.intersection(*candidate_sets))

    if not common:
        raise RuntimeError(
            "VALIDATION_REVIEW_REQUIRED: 5-Seed 공통 epoch 없음"
        )

    return {
        "dataset": dataset,
        "seed_count": 5,
        "common_epochs": common,
        "validation": seeds,
        "selected_epoch": None,
        "selection_method": None,
        "status": "EPOCH_SELECTION_PENDING_REVIEW",
        "test_labels_used": False,
    }


def save_epoch_review(root=ROOT):
    root = Path(root)
    result = build_epoch_review(root)
    output = root / "epoch_review.json"

    if output.exists() or output.is_symlink():
        raise RuntimeError(
            "기존 epoch_review.json 덮어쓰기 금지"
        )

    fd, name = tempfile.mkstemp(
        prefix=".epoch-review-", dir=root
    )
    temporary = Path(name)

    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=2)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())

        # 기존 파일을 덮어쓰지 않고 새 파일만 생성
        os.link(temporary, output)
    finally:
        temporary.unlink(missing_ok=True)

    print("공통 epoch 후보:", result["common_epochs"])
    print("상태:", result["status"])
    print("검토 파일:", output)
    return result


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--dataset", choices=tuple(DATASETS), required=True
    )
    args = parser.parse_args()
    save_epoch_review(root_for_dataset(args.dataset))
