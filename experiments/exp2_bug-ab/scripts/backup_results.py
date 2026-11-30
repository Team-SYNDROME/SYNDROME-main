#!/usr/bin/env python3
"""Lossless, verified backup for completed Bug A/B experiments."""

import hashlib
import os
import shutil
import tarfile
from pathlib import Path


class BackupError(RuntimeError):
    pass


def sha256_file(path):
    digest = hashlib.sha256()

    with Path(path).open("rb") as file:
        for block in iter(lambda: file.read(8 * 1024 * 1024), b""):
            digest.update(block)

    return digest.hexdigest()


def create_verified_backup(run_root, backup_dir):
    run_root = Path(run_root).resolve(strict=True)
    backup_dir = Path(backup_dir).resolve(strict=True)

    if not run_root.is_dir() or not backup_dir.is_dir():
        raise BackupError("CRITICAL: 백업 경로 오류")

    if run_root == backup_dir or run_root in backup_dir.parents:
        raise BackupError("CRITICAL: 원본 내부 백업 금지")

    if backup_dir in run_root.parents:
        raise BackupError("CRITICAL: 원본 상위 경로 백업 금지")

    required = (
        "metrics_summary.csv",
        "bug_effects.csv",
        "latest-run-summary.json",
        "run_state.jsonl",
    )

    for name in required:
        file = run_root / name
        if not file.is_file() or file.is_symlink():
            raise BackupError(f"CRITICAL: 필수 결과 누락: {name}")

    # Permit only valid symlinks contained within this experiment.
    for root, dirs, files in os.walk(run_root, followlinks=False):
        for name in dirs + files:
            item = Path(root) / name
            if item.is_symlink():
                try:
                    target = item.resolve(strict=True)
                except (OSError, RuntimeError) as exc:
                    raise BackupError(
                        f"CRITICAL: 손상된 심볼릭 링크: {item}"
                    ) from exc
                if not target.is_relative_to(run_root):
                    raise BackupError(
                        f"CRITICAL: 외부 심볼릭 링크: {item}"
                    )
                continue
            if not item.is_dir() and not item.is_file():
                raise BackupError(
                    f"CRITICAL: 특수 파일 발견: {item}"
                )

    free = shutil.disk_usage(backup_dir).free
    source_bytes = sum(
        item.stat().st_size
        for item in run_root.rglob("*")
        if item.is_file() and not item.is_symlink()
    )

    # Conservative preflight: allow for incompressible source data.
    if free < source_bytes + 100 * 1024**3:
        raise BackupError(
            "RESOURCE_WAIT: 백업용 저장공간 부족"
        )

    archive_name = (
        f"{run_root.parent.parent.name}-"
        f"{run_root.parent.name}-"
        f"{run_root.name}.tar.gz"
    )
    archive = backup_dir / archive_name
    checksum = backup_dir / f"{archive.name}.sha256"
    temporary = backup_dir / f".{archive.name}.partial"

    for item in (archive, checksum, temporary):
        if item.exists() or item.is_symlink():
            raise BackupError(
                f"CRITICAL: 기존 백업 파일 충돌: {item}"
            )

    def archive_filter(member):
        if member.issym():
            relative = Path(member.name).relative_to(run_root.name)
            source_link = run_root / relative
            target = source_link.resolve(strict=True)
            if not target.is_relative_to(run_root):
                raise BackupError(
                    f"CRITICAL: 외부 심볼릭 링크: {source_link}"
                )
            member.linkname = os.path.relpath(
                target, start=source_link.parent
            )
        return member

    try:
        with tarfile.open(temporary, "w:gz") as tar:
            tar.add(
                run_root,
                arcname=run_root.name,
                recursive=True,
                filter=archive_filter,
            )

        digest = sha256_file(temporary)

        # Verify that the archive can be fully read.
        with tarfile.open(temporary, "r:gz") as tar:
            for member in tar:
                if member.issym():
                    if os.path.isabs(member.linkname):
                        raise BackupError(
                            "CRITICAL: 압축본에 절대경로 링크 존재"
                        )
                    relative = Path(member.name).relative_to(run_root.name)
                    source_link = run_root / relative
                    target = (
                        source_link.parent / member.linkname
                    ).resolve(strict=True)
                    if not target.is_relative_to(run_root):
                        raise BackupError(
                            "CRITICAL: 압축본 링크 경로 이탈"
                        )
                extracted = tar.extractfile(member) if member.isfile() else None
                if extracted is not None:
                    while extracted.read(8 * 1024 * 1024):
                        pass
                    extracted.close()

        if sha256_file(temporary) != digest:
            raise BackupError("CRITICAL: 압축 백업 해시 불일치")

        os.link(temporary, archive)
        checksum.write_text(
            f"{digest}  {archive.name}\n",
            encoding="utf-8",
        )
        return {
            "archive": str(archive),
            "checksum": str(checksum),
            "sha256": digest,
            "archive_bytes": archive.stat().st_size,
        }
    finally:
        if temporary.exists():
            temporary.unlink()


if __name__ == "__main__":
    print("BACKUP MODULE READY")
    print("실제 백업은 실행하지 않았습니다.")
