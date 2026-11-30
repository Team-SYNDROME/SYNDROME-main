"""Discover CADETS validation outputs from five POI seed artifacts."""

from pathlib import Path

ROOT = Path("/mnt/ssd4t/swupbl/experiments/poi/cadets")


def collect_validation_paths(root=ROOT):
    root = Path(root)
    result = {}
    epochs = set()

    for seed in range(5):
        artifact = root / f"seed_{seed}"

        if not artifact.is_dir() or artifact.is_symlink():
            raise RuntimeError(
                f"VALIDATION_PENDING: Seed {seed} 산출물 없음"
            )

        paths = sorted(
            artifact.glob(
                "training/**/CADETS_E3/edge_losses/"
                "val/model_epoch_*"
            )
        )

        paths = [
            p for p in paths
            if p.is_dir()
            and not p.is_symlink()
            and any(p.glob("*.csv"))
        ]

        if len(paths) != 1:
            raise RuntimeError(
                f"VALIDATION_REVIEW_REQUIRED: Seed {seed} "
                f"Validation 후보 {len(paths)}개. "
                "사용할 epoch를 명시적으로 선정해야 합니다."
            )

        path = paths[0]
        epochs.add(path.name)
        result[seed] = path

    if len(epochs) != 1:
        raise RuntimeError(
            "VALIDATION_REVIEW_REQUIRED: "
            "Seed별 Validation epoch가 다릅니다."
        )

    return result


if __name__ == "__main__":
    paths = collect_validation_paths()
    for seed, path in paths.items():
        print(f"Seed {seed}: {path}")
