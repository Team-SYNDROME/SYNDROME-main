"""Human-approved POI calibration application."""

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

from poi_calibration_review import review_calibration
from poi_dataset_scope import DATASETS, root_for_dataset, name_for_root

ROOT = Path("/mnt/ssd4t/swupbl")
BASE = ROOT / "experiments/poi/cadets"
APPROVAL = BASE / "calibration_approval.json"
APPLY = Path(__file__).with_name("poi_apply_calibration.py")


def approve(calibration_dir, apply=False):
    calibration_dir = Path(calibration_dir)
    dataset = name_for_root(calibration_dir)
    approval_path = calibration_dir / "calibration_approval.json"
    report = review_calibration(calibration_dir)

    print("\n===== 최종 승인 검토 =====")
    print("K:", report["k"])
    print("alpha:", report["alpha"])
    print("epoch:", report["epoch"])
    print("SHA-256:", report["calibration_sha256"])

    if not apply:
        print("DRY RUN: 승인 및 설정 변경 없음")
        return report

    if approval_path.exists() or approval_path.is_symlink():
        raise RuntimeError("기존 승인 파일 존재: 덮어쓰기 금지")

    confirmation = input(
        f"최종 승인하려면 K={report['k']} "
        f"alpha={report['alpha']} 입력: "
    ).strip()

    expected = f"K={report['k']} alpha={report['alpha']}"

    if confirmation != expected:
        raise RuntimeError("승인 취소: 입력 불일치")

    # 승인 전 설정 반영. 실패하면 승인 파일을 생성하지 않는다.
    subprocess.run(
        [
            sys.executable,
            str(APPLY),
            "--calibration",
            str(calibration_dir / "calibration_final.json"),
            "--apply",
        ],
        check=True,
    )

    record = {
        "dataset": dataset,
        "approved": True,
        "calibration_sha256": report["calibration_sha256"],
        "k": report["k"],
        "alpha": report["alpha"],
        "epoch": report["epoch"],
        "approval_method": "EXPLICIT_OPERATOR_CONFIRMATION",
    }

    # 기존 승인 파일 덮어쓰기 방지
    fd = os.open(
        str(approval_path),
        os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
        0o600,
    )

    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(record, f, ensure_ascii=False, indent=2)
        f.write("\n")
        f.flush()
        os.fsync(f.fileno())

    # 승인 파일과 실제 6개 YAML을 재검증
    from poi_calibration_guard import check_calibration
    check_calibration(dataset)

    print("PASS: K·alpha 최종 승인 및 설정 검증")
    return record


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--approve",
        action="store_true",
        help="실제 승인 및 YAML 6개 반영",
    )
    parser.add_argument("--dataset", choices=tuple(DATASETS), required=True)
    args = parser.parse_args()

    approve(root_for_dataset(args.dataset), apply=args.approve)
