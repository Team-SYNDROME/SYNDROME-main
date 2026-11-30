#!/usr/bin/env python3
"""Verify the pinned PIDSMaker code revisions."""

import subprocess
from pathlib import Path

from dataset_code import code_dir

ROOT = Path("/mnt/ssd4t/swupbl")

OFFICIAL_SHA = "438a05a7c55256f639e5b5945cf4828fe3ee078e"
FIXED_SHA = "27761feae0ff55a460930b5f1103c13f8925d514"


def verify_repo(name, expected_sha):
    repo = ROOT / name

    if not (repo / ".git").exists():
        raise RuntimeError(f"CRITICAL: Git 저장소 없음: {repo}")

    result = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=True,
    )
    actual_sha = result.stdout.strip()

    if actual_sha != expected_sha:
        raise RuntimeError(
            f"CRITICAL: {name} 커밋 불일치 "
            f"(expected={expected_sha}, actual={actual_sha})"
        )

    status = subprocess.run(
        ["git", "-C", str(repo), "status", "--porcelain"],
        capture_output=True,
        text=True,
        check=True,
    )

    if status.stdout.strip():
        if name == "pidsmaker":
            print(
                "WARNING: 공식 저장소에 작업 트리 변경 사항이 있습니다. "
                "Bug A/B 실행에는 수정본 저장소만 사용합니다."
            )
        else:
            raise RuntimeError(
                f"CRITICAL: {name} 작업 트리에 변경 사항 존재"
            )

    return actual_sha


def verify_revisions(dataset):
    official = verify_repo("pidsmaker", OFFICIAL_SHA)
    fixed = verify_repo(code_dir(dataset).name, FIXED_SHA)

    print("공식 main 커밋:", official)
    print("버그 수정본 커밋:", fixed)
    print("REVISION_OK: 코드 버전 검증 통과")

    return fixed


if __name__ == "__main__":
    try:
        verify_revisions()
    except (RuntimeError, subprocess.SubprocessError, OSError) as exc:
        print(exc)
        raise SystemExit(2)
