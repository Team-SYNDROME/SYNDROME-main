#!/usr/bin/env python3
"""Publish completed POI seed backups in the existing receiver format."""

import argparse
import hashlib
import os
import shutil
import tarfile
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from poi_backup_cli import completed, sources

ROOT = Path("/mnt/ssd4t/swupbl/experiments/poi")
OUT = Path("/mnt/ssd4t/swupbl/bug-ab-backups")

DATASETS = {
    "CADETS_E3": "cadets",
    "THEIA_E3": "theia",
    "CLEARSCOPE_E3": "clearscope",
}

TEAMS = ("member1", "member2", "member3", "member4")


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def publish(team, dataset, seed):
    if not completed(dataset, seed):
        raise RuntimeError(
            "NOT_READY: Binary, Top-k, Dynamic 완료 후 백업 가능"
        )

    source = ROOT / DATASETS[dataset] / f"seed_{seed}"

    if not source.is_dir() or source.is_symlink():
        raise RuntimeError("실험 결과 폴더가 없거나 잘못된 경로")

    OUT.mkdir(parents=True, exist_ok=True)

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    identifier = hashlib.sha256(
        f"{team}|{dataset}|{seed}|{stamp}".encode()
    ).hexdigest()[:16]
    filename = f"{team}-POI_{dataset}-{identifier}.tar.gz"

    final_archive = OUT / filename
    final_checksum = OUT / (filename + ".sha256")

    # Temporary files remain in the same filesystem for atomic publication.
    fd, temp_name = tempfile.mkstemp(
        prefix=".poi-backup-",
        suffix=".partial",
        dir=OUT,
    )
    os.close(fd)
    temporary = Path(temp_name)

    try:
        # Reject broken, external, and cross-seed symlinks first.
        sources(source, float("inf"))
        import posixpath
        seed_root = source.resolve(strict=True)

        def portable_member(info):
            name = info.name.rstrip("/")
            if info.issym():
                original = seed_root / Path(name).relative_to(source.name)
                target = original.resolve(strict=True)

                if not target.is_relative_to(seed_root):
                    raise RuntimeError("Seed 외부 링크 차단")

                target_name = (
                    source.name + "/" +
                    target.relative_to(seed_root).as_posix()
                )
                info.linkname = posixpath.relpath(
                    target_name, posixpath.dirname(name)
                )
            elif not (info.isfile() or info.isdir()):
                raise RuntimeError("허용되지 않은 압축 항목")

            return info

        with tarfile.open(
            temporary, "w:gz", dereference=False
        ) as tar:
            tar.add(
                source,
                arcname=source.name,
                recursive=True,
                filter=portable_member,
            )

        # Verify archive integrity and reject unsafe entry types.
        with tarfile.open(temporary, "r:gz") as tar:
            members = tar.getmembers()
            if not members:
                raise RuntimeError("압축 파일이 비어 있습니다")

            for member in members:
                if member.issym():
                    import posixpath
                    if posixpath.isabs(member.linkname):
                        raise RuntimeError("절대경로 링크 차단")

                    target = posixpath.normpath(
                        posixpath.join(
                            posixpath.dirname(member.name),
                            member.linkname,
                        )
                    )
                    names = {
                        m.name.rstrip("/") for m in members
                    }
                    if (
                        not target.startswith(source.name + "/")
                        or target not in names
                    ):
                        raise RuntimeError("안전하지 않은 링크 대상")
                elif not (member.isfile() or member.isdir()):
                    raise RuntimeError("허용되지 않은 압축 항목")
                if not (
                    member.name == source.name
                    or member.name.startswith(source.name + "/")
                ):
                    raise RuntimeError("압축 대상 범위 오류")
                if member.isfile():
                    stream = tar.extractfile(member)
                    if stream is None:
                        raise RuntimeError("압축 항목 읽기 실패")
                    with stream:
                        while stream.read(1024 * 1024):
                            pass

        checksum = sha256(temporary)
        checksum_text = f"{checksum}  {filename}\n"

        if final_archive.exists() or final_checksum.exists():
            raise RuntimeError("동일한 백업 파일이 이미 존재합니다")

        # Receiver only sees a backup as ready after checksum publication.
        os.chmod(temporary, 0o644)
        os.replace(temporary, final_archive)

        checksum_tmp = OUT / ("." + filename + ".sha256.partial")
        try:
            checksum_tmp.write_text(
                checksum_text, encoding="ascii"
            )
            os.replace(checksum_tmp, final_checksum)
        except Exception:
            checksum_tmp.unlink(missing_ok=True)
            raise

        print("[SERVER BACKUP READY]", filename)
        print("[SHA256 VERIFIED]", checksum)
        print("[PATH]", final_archive)
        print("[INFO] 서버 원본 유지")
        print("[INFO] PC 수신 여부는 별도로 확인 필요")

    finally:
        temporary.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--team", required=True, choices=TEAMS)
    parser.add_argument("--dataset", required=True, choices=DATASETS)
    parser.add_argument("--seed", required=True, type=int, choices=range(5))
    args = parser.parse_args()
    publish(args.team, args.dataset, args.seed)


if __name__ == "__main__":
    main()
