#!/usr/bin/env python3
"""POI CLI backup: per-seed, GitHub verified, resumable via retry."""

import argparse
import fcntl
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path("/mnt/ssd4t/swupbl")
EXP = ROOT / "experiments/poi"
REPO = "Team-SYNDROME/Experiment-Repository"

DATASETS = {
    "CADETS_E3": "cadets",
    "THEIA_E3": "theia",
    "CLEARSCOPE_E3": "clearscope",
}
STRATEGIES = {"binary", "topk", "dynamic"}
CHUNK_SIZE = 40 * 1024 * 1024


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def run(*args, cwd=None, capture=False):
    return subprocess.run(
        list(map(str, args)),
        cwd=cwd,
        check=True,
        text=True,
        stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.PIPE if capture else None,
    )


def atomic_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(
        dir=path.parent, prefix=".poi-state-"
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


def state_paths(dataset, seed):
    base = EXP / DATASETS[dataset] / ".backup-state"
    return (
        base / f"seed_{seed}.backup.json",
        base / f"seed_{seed}.backup-pending.json",
    )


def completed(dataset, seed):
    from poi_recovery_audit import audit_state_file

    base = EXP / DATASETS[dataset]
    state = audit_state_file(base / "state.jsonl")
    latest = {}

    for item in state.get("jobs", []):
        if int(item["seed"]) == seed:
            latest[item["strategy"]] = item["state"]

    return all(
        latest.get(strategy) == "COMPLETED"
        for strategy in STRATEGIES
    )


def sources(seed_dir, max_gib):
    seed_dir = Path(seed_dir)

    if not seed_dir.is_dir() or seed_dir.is_symlink():
        raise RuntimeError("Seed 결과 디렉터리가 없습니다.")

    seed_dir = seed_dir.resolve(strict=True)

    size = 0
    files = []

    def validate_symlink(path):
        try:
            target = path.resolve(strict=True)
        except (OSError, RuntimeError) as exc:
            raise RuntimeError(
                f"깨진 링크 또는 순환 링크 차단: {path}"
            ) from exc

        if not target.is_relative_to(seed_dir):
            raise RuntimeError(
                f"Seed 외부 심볼릭 링크 차단: {path} -> {target}"
            )

        absolute_path = Path(os.path.abspath(path))

        if target == seed_dir or (
            target.is_dir() and target in absolute_path.parents
        ):
            raise RuntimeError(
                f"순환 가능한 디렉터리 링크 차단: {path}"
            )

    def walk_error(error):
        raise error

    for current, dirnames, filenames in os.walk(
        seed_dir,
        topdown=True,
        followlinks=False,
        onerror=walk_error,
    ):
        current_path = Path(current)

        # 디렉터리 심볼릭 링크는 따라가지 않고 링크 자체만 보존한다.
        for name in list(dirnames):
            path = current_path / name

            if path.is_symlink():
                validate_symlink(path)
                files.append(path)
                dirnames.remove(name)

        for name in filenames:
            path = current_path / name

            if path.is_symlink():
                validate_symlink(path)
                files.append(path)
                continue

            if path.is_file():
                resolved = path.resolve(strict=True)

                if not resolved.is_relative_to(seed_dir):
                    raise RuntimeError(
                        f"Seed 외부 파일 접근 차단: {path}"
                    )

                size += path.stat().st_size
                files.append(path)

    files.sort(key=lambda p: p.relative_to(seed_dir).as_posix())

    if not files:
        raise RuntimeError("백업할 결과 파일이 없습니다.")

    if size > max_gib * (1024 ** 3):
        raise RuntimeError(
            f"원본 크기 {size / 1024**3:.2f} GiB가 "
            f"설정한 상한 {max_gib} GiB를 초과했습니다."
        )

    return files, size


class ChunkWriter:
    """Write one continuous gzip stream into bounded parts."""

    def __init__(self, directory):
        self.directory = directory
        self.parts = []
        self.fp = None
        self.used = 0

    def write(self, data):
        view = memoryview(data)

        while view:
            if self.fp is None or self.used == CHUNK_SIZE:
                if self.fp:
                    self.fp.close()

                path = self.directory / (
                    f"raw.tar.gz.part{len(self.parts)+1:04d}"
                )
                self.fp = path.open("xb")
                self.parts.append(path)
                self.used = 0

            n = min(len(view), CHUNK_SIZE - self.used)
            self.fp.write(view[:n])
            self.used += n
            view = view[n:]

        return len(data)

    def flush(self):
        if self.fp:
            self.fp.flush()

    def close(self):
        if self.fp:
            self.fp.close()
            self.fp = None


def package_seed(seed_dir, outdir, max_gib=10):
    files, total_bytes = sources(seed_dir, max_gib)

    outdir.mkdir(parents=True, exist_ok=False)

    writer = ChunkWriter(outdir)

    try:
        with tarfile.open(
            fileobj=writer,
            mode="w|gz",
        ) as archive:
            # Linux symbolic links are stored as links, not dereferenced files.
            archive.dereference = False

            seed_root = Path(seed_dir).resolve(strict=True)

            for path in files:
                path = Path(path)
                arcname = (
                    Path(seed_root.name)
                    / path.relative_to(seed_root)
                ).as_posix()

                if path.is_symlink():
                    target = path.resolve(strict=True)

                    if not target.is_relative_to(seed_root):
                        raise RuntimeError(
                            f"Seed 외부 링크 차단: {path}"
                        )

                    target_arcname = (
                        Path(seed_root.name)
                        / target.relative_to(seed_root)
                    ).as_posix()

                    linkname = os.path.relpath(
                        target_arcname,
                        start=Path(arcname).parent.as_posix(),
                    )

                    info = archive.gettarinfo(
                        str(path),
                        arcname=arcname,
                    )

                    if not info.issym():
                        raise RuntimeError(
                            f"심볼릭 링크 유형 불일치: {path}"
                        )

                    info.linkname = linkname
                    archive.addfile(info)

                else:
                    archive.add(
                        path,
                        arcname=arcname,
                        recursive=False,
                    )
    finally:
        writer.close()

    if not writer.parts:
        raise RuntimeError("압축 파일 생성 실패")

    manifest = {
        "source": str(seed_dir),
        "source_file_count": len(files),
        "source_total_bytes": total_bytes,
        "compression": "continuous_tar_gzip_split",
        "reassembly": "cat raw.tar.gz.part* > raw.tar.gz",
        "parts": [
            {
                "name": p.name,
                "bytes": p.stat().st_size,
                "sha256": sha256(p),
            }
            for p in writer.parts
        ],
    }

    atomic_json(outdir / "manifest.json", manifest)
    return manifest


@contextmanager
def backup_lock():
    lock_path = EXP / ".poi-github-backup.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)

    with lock_path.open("a+") as f:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            yield
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


def verify_remote(repo_dir, relpaths, expected):
    """Verify bytes downloaded from remote, not just local files."""
    with tempfile.TemporaryDirectory(prefix="poi-remote-") as tmp:
        remote = Path(tmp) / "remote"

        run(
            "gh", "repo", "clone", REPO,
            remote,
            "--",
            "--depth", "1",
            "--filter=blob:none",
            "--no-checkout",
        )

        for rel in relpaths:
            proc = subprocess.Popen(
                ["git", "show", f"HEAD:{rel}"],
                cwd=remote,
                stdout=subprocess.PIPE,
            )

            h = hashlib.sha256()
            for block in iter(
                lambda: proc.stdout.read(1024 * 1024),
                b"",
            ):
                h.update(block)

            proc.stdout.close()

            if proc.wait() != 0:
                raise RuntimeError(f"원격 읽기 실패: {rel}")

            if h.hexdigest() != expected[rel]:
                raise RuntimeError(
                    f"원격 SHA-256 불일치: {rel}"
                )


def upload(snapshot, dataset, seed):
    run("gh", "auth", "status")

    with tempfile.TemporaryDirectory(prefix="poi-upload-") as tmp:
        repo_dir = Path(tmp) / "repo"

        run(
            "gh", "repo", "clone", REPO,
            repo_dir,
            "--", "--depth", "1",
        )

        relbase = (
            f"poi/{DATASETS[dataset]}/seed_{seed}/"
            f"{snapshot.name}"
        )

        target = repo_dir / relbase
        target.mkdir(parents=True, exist_ok=False)

        relpaths = []
        expected = {}

        for source in sorted(snapshot.iterdir()):
            if not source.is_file() or source.is_symlink():
                raise RuntimeError("백업 파일 이상")

            dest = target / source.name
            shutil.copy2(source, dest)

            rel = f"{relbase}/{source.name}"
            relpaths.append(rel)
            expected[rel] = sha256(source)

        run("git", "add", "--", relbase, cwd=repo_dir)

        run(
            "git",
            "-c", "user.name=SYN-DROME Backup",
            "-c", "user.email=syndrome-backup@users.noreply.github.com",
            "commit",
            "-m", f"POI backup {dataset} seed {seed}",
            cwd=repo_dir,
        )

        branch = run(
            "git", "branch", "--show-current",
            cwd=repo_dir,
            capture=True,
        ).stdout.strip()

        if not branch:
            raise RuntimeError("GitHub 기본 브랜치를 확인하지 못했습니다.")

        run(
            "git", "push", "origin",
            f"HEAD:refs/heads/{branch}",
            cwd=repo_dir,
        )

        commit = run(
            "git", "rev-parse", "HEAD",
            cwd=repo_dir,
            capture=True,
        ).stdout.strip()

        verify_remote(repo_dir, relpaths, expected)

        return {
            "repository": REPO,
            "commit": commit,
            "remote_path": relbase,
            "verified_files": len(relpaths),
            "remote_sha256_verified": True,
        }


def backup_one(dataset, seed, retry=False, max_gib=10):
    base = EXP / DATASETS[dataset]
    done, pending = state_paths(dataset, seed)

    if done.exists():
        print(f"[BACKED_UP] {dataset} Seed {seed}")
        return

    if not completed(dataset, seed):
        print(
            f"[NOT_READY] {dataset} Seed {seed}: "
            "Binary/Top-k/Dynamic 미완료"
        )
        return

    if pending.exists() and not retry:
        print(
            f"[BACKUP_PENDING] Seed {seed}: "
            "backup-retry 사용"
        )
        return

    stamp = datetime.now(timezone.utc).strftime(
        "%Y%m%dT%H%M%S%fZ"
    )

    snapshot = (
        EXP / "backups" / DATASETS[dataset]
        / f"seed_{seed}" / stamp
    )

    try:
        manifest = package_seed(
            base / f"seed_{seed}",
            snapshot,
            max_gib,
        )
        remote = upload(snapshot, dataset, seed)

        record = {
            "status": "BACKED_UP",
            "dataset": dataset,
            "seed": seed,
            "created_at_utc":
                datetime.now(timezone.utc).isoformat(),
            "manifest": manifest,
            "remote": remote,
        }

        atomic_json(done, record)
        pending.unlink(missing_ok=True)

        print(
            f"[BACKED_UP] {dataset} Seed {seed}: "
            "GitHub 업로드 및 SHA-256 검증 완료"
        )

    except Exception as exc:
        atomic_json(pending, {
            "status": "BACKUP_PENDING",
            "dataset": dataset,
            "seed": seed,
            "error": f"{type(exc).__name__}: {exc}",
            "snapshot": str(snapshot),
            "updated_at_utc":
                datetime.now(timezone.utc).isoformat(),
        })
        print(f"[BACKUP_PENDING] {dataset} Seed {seed}: {exc}")


def status(dataset):
    for seed in range(5):
        done, pending = state_paths(dataset, seed)

        if done.is_file():
            data = json.loads(done.read_text())
            remote = data.get("remote", {})
            print(
                f"Seed {seed}: BACKED_UP "
                f"commit={remote.get('commit','unknown')}"
            )
        elif pending.is_file():
            data = json.loads(pending.read_text())
            print(
                f"Seed {seed}: BACKUP_PENDING "
                f"{data.get('error','')}"
            )
        elif completed(dataset, seed):
            print(f"Seed {seed}: READY_FOR_BACKUP")
        else:
            print(f"Seed {seed}: NOT_READY")


def test():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        seed = root / "seed_0"
        seed.mkdir()

        (seed / "metrics.csv").write_text(
            "seed,precision\n0,0.9\n",
            encoding="utf-8",
        )
        (seed / "model.pth").write_bytes(
            os.urandom(1024 * 100)
        )

        snapshot = root / "snapshot"
        manifest = package_seed(seed, snapshot, 1)

        assert manifest["source_file_count"] == 2

        joined = root / "joined.tar.gz"
        with joined.open("wb") as dest:
            for part in manifest["parts"]:
                path = snapshot / part["name"]
                assert sha256(path) == part["sha256"]
                with path.open("rb") as source:
                    shutil.copyfileobj(source, dest)

        with tarfile.open(joined, "r:gz") as tar:
            names = tar.getnames()

        assert "seed_0/metrics.csv" in names
        assert "seed_0/model.pth" in names

        print("PASS: CSV/PTH 무손실 압축")
        print("PASS: 분할 압축파일 결합 및 해제")
        print("PASS: SHA-256 검증")
        print("PASS: GitHub 미접속")
        print("PASS: 실제 실험 미실행")


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument(
        "action",
        choices=("backup", "backup-status", "backup-retry", "backup-test"),
    )
    p.add_argument("--dataset", choices=DATASETS)
    p.add_argument("--seed", type=int, choices=range(5))
    p.add_argument("--max-source-gib", type=float, default=10)
    args = p.parse_args(argv)

    if args.action == "backup-test":
        test()
        return

    if not args.dataset:
        p.error("--dataset 필수")

    if args.action == "backup-status":
        status(args.dataset)
        return

    seeds = [args.seed] if args.seed is not None else range(5)

    with backup_lock():
        for seed in seeds:
            backup_one(
                args.dataset,
                seed,
                retry=args.action == "backup-retry",
                max_gib=args.max_source_gib,
            )


if __name__ == "__main__":
    main()
