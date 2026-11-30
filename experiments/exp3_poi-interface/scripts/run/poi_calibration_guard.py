"""Check approved five-seed calibration before POI execution."""

import json
import math
from pathlib import Path

import yaml
from poi_dataset_scope import DATASETS, root_for_dataset

ROOT = Path("/mnt/ssd4t/swupbl")
CALIBRATION = (
    ROOT / "experiments/poi/cadets/calibration_final.json"
)
APPROVAL = (
    ROOT / "experiments/poi/cadets/calibration_approval.json"
)




def check_calibration(dataset):
    if dataset not in DATASETS:
        raise ValueError("Invalid dataset")
    base = root_for_dataset(dataset)
    calibration_file = base / "calibration_final.json"
    approval_file = base / "calibration_approval.json"
    if not calibration_file.is_file() or calibration_file.is_symlink():
        raise RuntimeError(
            "CALIBRATION_REQUIRED: "
            "데이터셋별 5-Seed 최종 보정 파일이 없습니다."
        )

    if not approval_file.is_file() or approval_file.is_symlink():
        raise RuntimeError(
            "CALIBRATION_REQUIRED: "
            "최종 보정 결과 승인 파일이 없습니다."
        )

    calibration = json.loads(
        calibration_file.read_text(encoding="utf-8")
    )
    approval = json.loads(
        approval_file.read_text(encoding="utf-8")
    )

    if calibration.get("dataset") != dataset:
        raise RuntimeError("보정 데이터셋 오류")

    if calibration.get("source_split") != "validation":
        raise RuntimeError("Validation 외 데이터 사용 불가")

    if calibration.get("status") != "CALIBRATED_PENDING_REVIEW":
        raise RuntimeError("5-Seed 보정 결과 상태 오류")

    if set(calibration.get("seeds", {})) != {
        str(i) for i in range(5)
    }:
        raise RuntimeError("Seed 0~4 보정 자료 누락")

    import hashlib
    digest = hashlib.sha256(
        calibration_file.read_bytes()
    ).hexdigest()

    if (
        approval.get("approved") is not True
        or approval.get("calibration_sha256") != digest
    ):
        raise RuntimeError(
            "승인되지 않았거나 변경된 보정 결과입니다."
        )

    if approval.get("dataset") != dataset:
        raise RuntimeError("승인 데이터셋 불일치")

    k = calibration.get("k")
    alpha = calibration.get("alpha")

    if type(k) is not int or k < 1:
        raise RuntimeError("K 값 오류")

    if (
        isinstance(alpha, bool)
        or not isinstance(alpha, (int, float))
        or not math.isfinite(alpha)
        or not 0 < alpha <= 1
    ):
        raise RuntimeError("alpha 값 오류")

    for name in (DATASETS[dataset],):
        config_dir = ROOT / f"pidsmaker-poi-{name}/config"

        for mode in ("topk", "dynamic"):
            path = config_dir / f"velox_poi_{mode}.yml"

            if path.is_symlink() or not path.is_file():
                raise RuntimeError(f"설정 파일 없음: {path}")

            config = yaml.safe_load(
                path.read_text(encoding="utf-8")
            )

            settings = config["triage"]["depimpact"]

            if settings["poi_mode"] != mode:
                raise RuntimeError(f"전략 설정 오류: {path}")

            if (
                type(settings["poi_k"]) is not int
                or settings["poi_k"] != k
                or not math.isclose(
                    float(settings["poi_alpha"]),
                    float(alpha),
                    rel_tol=0,
                    abs_tol=1e-12,
                )
            ):
                raise RuntimeError(
                    f"보정값과 실행 설정 불일치: {path}"
                )

    print(
        f"CALIBRATION_OK: K={k}, alpha={alpha}",
        flush=True,
    )

    return calibration


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--dataset", choices=tuple(DATASETS), required=True)
    args = parser.parse_args()
    check_calibration(args.dataset)
