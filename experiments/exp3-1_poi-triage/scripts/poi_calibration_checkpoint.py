"""Inspect CADETS validation epochs after Binary completes."""

import re
from pathlib import Path
from poi_dataset_scope import name_for_root

ROOT = Path("/mnt/ssd4t/swupbl/experiments/poi/cadets")


def check_binary_calibration_checkpoint(root=ROOT):
    root = Path(root)
    dataset = name_for_root(root)
    per_seed = {}

    for seed in range(5):
        artifact = root / f"seed_{seed}"

        if not artifact.is_dir() or artifact.is_symlink():
            print(f"[VALIDATION PENDING] Seed {seed}: 산출물 없음")
            return False

        candidates = list(artifact.glob(
            f"training/**/{dataset}/edge_losses/val/model_epoch_*"
        ))

        epochs = set()

        for path in candidates:
            match = re.fullmatch(r"model_epoch_(\d+)", path.name)
            if (
                match
                and path.is_dir()
                and not path.is_symlink()
                and any(path.glob("*.csv"))
            ):
                epochs.add(int(match.group(1)))

        per_seed[seed] = epochs
        print(f"[VALIDATION] Seed {seed}: epochs={sorted(epochs)}")

    if any(not epochs for epochs in per_seed.values()):
        print("[CALIBRATION PENDING] Validation 결과 부족")
        return False

    common = set.intersection(*per_seed.values())
    print(f"[VALIDATION] 공통 epoch 후보: {sorted(common)}")

    if not common:
        print("[CALIBRATION BLOCKED] 공통 epoch 없음")
        return False

    print(
        "[CALIBRATION REVIEW] Validation 기반 epoch 선정 "
        "기준을 검증한 뒤 K·alpha 계산 필요"
    )
    return True


if __name__ == "__main__":
    check_binary_calibration_checkpoint()
