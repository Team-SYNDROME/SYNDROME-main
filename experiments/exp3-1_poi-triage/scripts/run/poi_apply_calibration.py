#!/usr/bin/env python3
"""Apply reviewed CADETS 5-seed calibration to POI configs."""

import argparse
import json
import math
import re
from pathlib import Path

ROOT = Path("/mnt/ssd4t/swupbl")
from poi_dataset_scope import DATASETS, name_for_root


def replace_setting(text, key, value):
    pattern = rf"(?m)^(\s*{re.escape(key)}:\s*)([^\n#]+)(\s*)$"
    matches = list(re.finditer(pattern, text))

    if len(matches) != 1:
        raise ValueError(f"{key} 설정이 정확히 1개여야 합니다.")

    return re.sub(
        pattern,
        lambda match: match.group(1) + str(value) + match.group(3),
        text,
        count=1,
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--calibration", required=True, type=Path)
    parser.add_argument(
        "--apply",
        action="store_true",
        help="검토된 보정값을 실제 설정 파일에 반영",
    )
    args = parser.parse_args()

    data = json.loads(
        args.calibration.read_text(encoding="utf-8")
    )

    if data.get("status") != "CALIBRATED_PENDING_REVIEW":
        raise ValueError("5-Seed 보정 결과 상태 오류")

    dataset = name_for_root(args.calibration.parent)
    if data.get("dataset") != dataset:
        raise ValueError("보정 결과와 대상 데이터셋 불일치")

    if data.get("source_split") != "validation":
        raise ValueError("Validation 결과만 허용")

    if set(data.get("seeds", {})) != {str(i) for i in range(5)}:
        raise ValueError("Seed 0~4 결과 누락")

    k = data["k"]
    alpha = data["alpha"]

    if type(k) is not int or k < 1:
        raise ValueError("K 값 오류")

    if (
        isinstance(alpha, bool)
        or not isinstance(alpha, (int, float))
        or not math.isfinite(alpha)
        or not 0 < alpha <= 1
    ):
        raise ValueError("alpha 값 오류")

    updates = []

    for name in (DATASETS[dataset],):
        config_dir = ROOT / f"pidsmaker-poi-{name}/config"

        for mode in ("topk", "dynamic"):
            path = config_dir / f"velox_poi_{mode}.yml"

            if path.is_symlink() or not path.is_file():
                raise ValueError(f"설정 파일 오류: {path}")

            original = path.read_text(encoding="utf-8")

            if f"poi_mode: {mode}" not in original:
                raise ValueError(f"POI 전략 설정 오류: {path}")

            updated = replace_setting(original, "poi_k", k)
            updated = replace_setting(updated, "poi_alpha", alpha)

            updates.append((path, original, updated))

    print(f"공통 K: {k}")
    print(f"공통 alpha: {alpha}")
    print(f"적용 대상: {len(updates)}개 설정 파일")

    for path, _, _ in updates:
        print(path)

    if not args.apply:
        print("\nDRY RUN: 파일은 수정하지 않았습니다.")
        return

    # 기존 파일을 백업한 후에만 변경한다.
    for path, original, _ in updates:
        backup = path.with_suffix(".yml.pre-calibration")
        with backup.open("x", encoding="utf-8") as file:
            file.write(original)

    for path, _, updated in updates:
        path.write_text(updated, encoding="utf-8")

    print("\n설정 적용 완료. 기존 설정 백업 생성 완료.")


if __name__ == "__main__":
    main()
