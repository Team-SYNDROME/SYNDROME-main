"""Validate CADETS K/alpha calibration before human approval."""

import hashlib
import json
import math
from pathlib import Path
from poi_dataset_scope import name_for_root

ROOT = Path("/mnt/ssd4t/swupbl/experiments/poi/cadets")


def review_calibration(root=ROOT):
    root = Path(root)
    dataset = name_for_root(root)

    final = root / "calibration_final.json"
    selection = root / "epoch_selection.json"

    for path in (final, selection):
        if path.is_symlink() or not path.is_file():
            raise RuntimeError(
                f"CALIBRATION_REVIEW_REQUIRED: {path.name} 없음"
            )

    raw = final.read_bytes()
    result = json.loads(raw)
    epoch = json.loads(selection.read_text(encoding="utf-8"))

    if result.get("dataset") != dataset or epoch.get("dataset") != dataset:
        raise RuntimeError("CRITICAL: 데이터셋별 보정/Epoch 기록 불일치")

    if result.get("source_split") != "validation":
        raise RuntimeError("CRITICAL: Validation 외 결과 사용 금지")

    if set(result.get("seeds", {})) != {str(i) for i in range(5)}:
        raise RuntimeError("CRITICAL: Seed 누락")

    if result.get("status") != "CALIBRATED_PENDING_REVIEW":
        raise RuntimeError("CRITICAL: 보정 결과 상태 불일치")

    if epoch.get("status") != "EPOCH_SELECTED_PENDING_APPROVAL":
        raise RuntimeError("CRITICAL: epoch 선정 상태 불일치")

    if epoch.get("selection_method") != "LAST_COMMON_VALIDATION_EPOCH":
        raise RuntimeError("CRITICAL: epoch 선정 기준 불일치")

    selected_epoch = epoch.get("selected_epoch")
    if type(selected_epoch) is not int:
        raise RuntimeError("CRITICAL: 선정 epoch 오류")

    if selected_epoch not in epoch.get("candidate_epochs", []):
        raise RuntimeError("CRITICAL: 공통 epoch 후보 불일치")

    k = result.get("k")
    alpha = result.get("alpha")
    ratio = result.get("selected_ratio")

    if type(k) is not int or k < 1:
        raise RuntimeError("CRITICAL: K 값 오류")

    if (
        isinstance(alpha, bool)
        or not isinstance(alpha, (int, float))
        or not math.isfinite(alpha)
        or not 0 < alpha <= 1
    ):
        raise RuntimeError("CRITICAL: alpha 값 오류")

    if (
        isinstance(ratio, bool)
        or not isinstance(ratio, (int, float))
        or not math.isfinite(ratio)
        or not 0 < ratio <= 1
    ):
        raise RuntimeError("CRITICAL: 후보 비율 오류")

    digest = hashlib.sha256(raw).hexdigest()

    report = {
        "dataset": dataset,
        "epoch": selected_epoch,
        "epoch_selection_method": epoch["selection_method"],
        "k": k,
        "alpha": alpha,
        "selected_ratio": ratio,
        "calibration_sha256": digest,
        "status": "PENDING_HUMAN_APPROVAL",
    }

    print("\n===== K·alpha 검토 =====")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print("\n승인 파일은 생성하지 않았습니다.")

    return report


if __name__ == "__main__":
    import argparse
    from poi_dataset_scope import DATASETS, root_for_dataset
    parser = argparse.ArgumentParser()
    parser.add_argument("--dataset", choices=tuple(DATASETS), required=True)
    args = parser.parse_args()
    review_calibration(root_for_dataset(args.dataset))
