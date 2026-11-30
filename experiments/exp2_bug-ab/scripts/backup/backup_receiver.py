#!/usr/bin/env python3
"""Cross-platform local backup receiver for SYN-DROME."""

import argparse
import hashlib
import json
import re
import shlex
import subprocess
import sys
import time
from pathlib import Path
from backup_receiver_lock import acquire_receiver_lock
from backup_location import (
    ask_backup_location,
    remember_successful_location,
)

TEAMS = ("member1", "member2", "member3", "member4")
REMOTE_DIR = "/mnt/ssd4t/swupbl/bug-ab-backups"
NAME_PATTERN = re.compile(
    r"^[a-z0-9_-]+-[A-Z0-9_]+-[0-9a-f]{16}\.tar\.gz$"
)


def sha256_file(path):
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(8 * 1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def ssh_output(host, remote_command):
    result = subprocess.run(
        ["ssh", "-o", "BatchMode=yes", host, remote_command],
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout


def list_remote_backups(host, team):
    script = (
        "import json,pathlib,re;"
        f"root=pathlib.Path({REMOTE_DIR!r});"
        f"team={team!r};"
        "pattern=re.compile("
        "r'^[a-z0-9_-]+-[A-Z0-9_]+-[0-9a-f]{16}\\.tar\\.gz$');"
        "names=sorted("
        "p.name for p in root.glob(team+'-*.tar.gz') "
        "if p.is_file() and not p.is_symlink() "
        "and pattern.fullmatch(p.name) "
        "and p.with_name(p.name+'.sha256').is_file() "
        "and not p.with_name(p.name+'.sha256').is_symlink());"
        "print(json.dumps(names))"
    )
    return json.loads(
        ssh_output(host, "python3 -c " + shlex.quote(script))
    )


def fetch_one(host, destination, filename):
    if not NAME_PATTERN.fullmatch(filename):
        raise ValueError("Invalid backup filename")

    archive = destination / filename
    checksum = destination / (filename + ".sha256")
    partial_archive = destination / (filename + ".partial")
    partial_checksum = destination / (filename + ".sha256.partial")

    paths = (archive, checksum, partial_archive, partial_checksum)

    for path in paths:
        if path.is_symlink():
            raise RuntimeError(f"Symbolic link rejected: {path}")

        if path.exists() and not path.is_file():
            raise RuntimeError(f"Unexpected file type: {path}")

    remote_archive = f"{host}:{REMOTE_DIR}/{filename}"
    remote_checksum = f"{host}:{REMOTE_DIR}/{filename}.sha256"

    if archive.exists() and checksum.exists():
        stored = checksum.read_text(encoding="utf-8").strip()
        if stored == f"{sha256_file(archive)}  {filename}":
            return "ALREADY_VERIFIED"

        raise RuntimeError("Existing backup checksum mismatch")

    # Discard only temporary files owned by this download workflow.
    for partial in (partial_archive, partial_checksum):
        if partial.exists():
            partial.unlink()

    # Obtain or validate the checksum manifest first.
    if checksum.exists():
        expected_line = checksum.read_text(encoding="utf-8").strip()
    else:
        subprocess.run(
            ["scp", "-B", remote_checksum, str(partial_checksum)],
            check=True,
        )
        expected_line = partial_checksum.read_text(
            encoding="utf-8"
        ).strip()

    expected_hash, separator, expected_name = expected_line.partition("  ")

    if (
        not separator
        or expected_name != filename
        or not re.fullmatch(r"[0-9a-f]{64}", expected_hash)
    ):
        partial_checksum.unlink(missing_ok=True)
        raise RuntimeError("Invalid SHA-256 manifest")

    try:
        if archive.exists():
            # Recover a previously completed archive whose manifest
            # was not finalized.
            if sha256_file(archive) != expected_hash:
                raise RuntimeError(
                    "Existing archive checksum mismatch; "
                    "manual inspection required"
                )
        else:
            subprocess.run(
                ["scp", "-B", remote_archive, str(partial_archive)],
                check=True,
            )

            if sha256_file(partial_archive) != expected_hash:
                raise RuntimeError(
                    "Downloaded archive SHA-256 mismatch"
                )

            partial_archive.rename(archive)

        if not checksum.exists():
            partial_checksum.rename(checksum)

        if sha256_file(archive) != expected_hash:
            raise RuntimeError("Final archive verification failed")

        return "DOWNLOADED_AND_VERIFIED"

    finally:
        for partial in (partial_archive, partial_checksum):
            if partial.exists():
                partial.unlink()



def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--team", choices=TEAMS, required=True)
    parser.add_argument(
        "--host",
        required=True,
        help="SSH destination, e.g. user@server-ip",
    )
    parser.add_argument("--interval", type=int, default=60)
    args = parser.parse_args()

    acquire_receiver_lock(args.team)

    if args.interval < 10:
        parser.error("--interval must be >= 10 seconds")

    print(f"Team: {args.team}")
    print("새 백업 발견 시 저장 위치를 입력받습니다.")
    print("Ctrl+C to stop.", flush=True)

    completed_this_session = set()
    active_batch = set()
    active_destination = None

    try:
        while True:
            try:
                names = set(list_remote_backups(args.host, args.team))

                # Only prompt when beginning a new batch.
                if not active_batch:
                    pending = names - completed_this_session

                    if pending:
                        for name in sorted(pending):
                            print(f"백업 파일 확인: {name}")

                        active_destination = ask_backup_location(
                            args.team
                        )
                        active_batch = set(pending)

                # Retry failures at the same destination without
                # prompting the user again.
                for name in sorted(active_batch & names):
                    try:
                        outcome = fetch_one(
                            args.host, active_destination, name
                        )

                        if outcome not in {
                            "DOWNLOADED_AND_VERIFIED",
                            "ALREADY_VERIFIED",
                        }:
                            raise RuntimeError(
                                f"Unexpected transfer result: {outcome}"
                            )

                        remember_successful_location(
                            args.team, active_destination
                        )

                        completed_this_session.add(name)
                        active_batch.remove(name)

                        print(f"VERIFIED: {name}", flush=True)

                    except Exception as exc:
                        print(
                            f"TRANSFER_FAILED: {name}: {exc}",
                            file=sys.stderr,
                            flush=True,
                        )

                # Release missing files so they cannot block new backups.
                missing = active_batch - names
                for name in sorted(missing):
                    print(
                        f"BACKUP_NOT_FOUND: {name}",
                        file=sys.stderr,
                        flush=True,
                    )

                active_batch.difference_update(missing)

                if not active_batch:
                    active_destination = None

            except Exception as exc:
                print(
                    f"CHECK_FAILED: {exc}",
                    file=sys.stderr,
                    flush=True,
                )

            time.sleep(args.interval)

    except KeyboardInterrupt:
        print("\\nBackup receiver stopped.")


if __name__ == "__main__":
    main()
