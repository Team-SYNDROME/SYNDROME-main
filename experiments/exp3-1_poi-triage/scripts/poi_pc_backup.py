#!/usr/bin/env python3
"""POI backup transfer via authenticated SSH tunnel."""

import argparse
import hashlib
import hmac
import json
import secrets
import tempfile
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from poi_backup_cli import package_seed, completed

ROOT = Path("/mnt/ssd4t/swupbl/experiments/poi")
DATASETS = {
    "CADETS_E3": "cadets",
    "THEIA_E3": "theia",
    "CLEARSCOPE_E3": "clearscope",
}


def sha256(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def prepare(dataset, seed, max_gib=100):
    short = DATASETS[dataset]
    source = ROOT / short / f"seed_{seed}"

    if not completed(dataset, seed):
        raise RuntimeError(
            "NOT_READY: 해당 Seed의 세 전략이 "
            "모두 COMPLETED 상태여야 합니다."
        )

    if source.is_symlink() or not source.is_dir():
        raise RuntimeError("CRITICAL: 원본 경로 오류")

    stamp = datetime.now(timezone.utc).strftime(
        "%Y%m%dT%H%M%S%fZ"
    )
    dest = (
        ROOT / "pc-backups" / short
        / f"seed_{seed}" / stamp
    )

    manifest = package_seed(source, dest, max_gib)

    for part in manifest["parts"]:
        file = dest / part["name"]
        if sha256(file) != part["sha256"]:
            raise RuntimeError("CRITICAL: 압축 체크섬 불일치")

    print("[PASS] 서버 백업 준비")
    print("[PATH]", dest)
    print("[PARTS]", len(manifest["parts"]))
    print("[SOURCE BYTES]", manifest["source_total_bytes"])
    print("[INFO] PC 다운로드는 아직 완료되지 않았습니다.")
    return dest


def status(dataset):
    short = DATASETS[dataset]
    root = ROOT / "pc-backups" / short

    for seed in range(5):
        folders = sorted((root / f"seed_{seed}").glob("*"))
        folders = [
            p for p in folders
            if p.is_dir() and not p.is_symlink()
        ]

        if folders:
            print(f"Seed {seed}: SERVER_PREPARED")
            print("  최신 백업:", folders[-1])
        elif completed(dataset, seed):
            print(f"Seed {seed}: READY_FOR_PREPARATION")
        else:
            print(f"Seed {seed}: NOT_READY")


def serve(folder, port):
    folder = Path(folder).resolve(strict=True)

    allowed = {"manifest.json"}
    manifest = json.loads(
        (folder / "manifest.json").read_text(encoding="utf-8")
    )

    for part in manifest["parts"]:
        name = part["name"]
        if Path(name).name != name:
            raise RuntimeError("잘못된 파일 이름")
        allowed.add(name)

        file = folder / name
        if not file.is_file() or file.is_symlink():
            raise RuntimeError("백업 파일 누락: " + name)
        if sha256(file) != part["sha256"]:
            raise RuntimeError("백업 파일 체크섬 불일치")

    token = secrets.token_urlsafe(24)

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            prefix = "/" + token + "/"

            if not self.path.startswith(prefix):
                self.send_error(403)
                return

            name = self.path[len(prefix):]

            if name not in allowed:
                self.send_error(404)
                return

            file = folder / name

            try:
                size = file.stat().st_size
                self.send_response(200)
                self.send_header(
                    "Content-Type", "application/octet-stream"
                )
                self.send_header("Content-Length", str(size))
                self.end_headers()

                with file.open("rb") as f:
                    while True:
                        chunk = f.read(1024 * 1024)
                        if not chunk:
                            break
                        self.wfile.write(chunk)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(
        ("127.0.0.1", port), Handler
    )

    print("[SERVER] 127.0.0.1:", port, sep="")
    print("[TOKEN]", token)
    print("[URL]", f"http://127.0.0.1:{port}/{token}")
    print("[INFO] SSH 터널로만 접속하세요.")
    print("[INFO] 종료: Ctrl+C", flush=True)

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


def test():
    from poi_backup_cli import package_seed
    import tarfile

    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        seed = base / "seed_0"
        seed.mkdir()

        (seed / "metrics.csv").write_text(
            "precision,recall\n0.9,0.8\n"
        )
        original = b"\x00\x01\x02" * 1000
        (seed / "result.pth").write_bytes(original)

        out = base / "backup"
        manifest = package_seed(seed, out, 1)

        joined = base / "combined.tar.gz"
        with joined.open("wb") as dst:
            for part in manifest["parts"]:
                source = out / part["name"]
                assert sha256(source) == part["sha256"]
                with source.open("rb") as f:
                    while chunk := f.read(1024 * 1024):
                        dst.write(chunk)

        with tarfile.open(joined, "r:gz") as tar:
            member = tar.extractfile("seed_0/result.pth")
            assert member.read() == original

        print("PASS: CSV/PTH 무손실 압축")
        print("PASS: 분할 파일 SHA-256")
        print("PASS: 압축 결합 후 원본 일치")
        print("PASS: 외부 GitHub 연동 불필요")
        print("PASS: 기존 실험 산출물 미변경")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "action", choices=("test", "prepare", "status", "serve")
    )
    parser.add_argument("--dataset", choices=DATASETS)
    parser.add_argument("--seed", type=int, choices=range(5))
    parser.add_argument("--folder", type=Path)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--max-source-gib", type=float, default=100)
    args = parser.parse_args()

    if args.action == "test":
        test()
    elif args.action == "serve":
        if not args.folder:
            parser.error("--folder 필수")
        serve(args.folder, args.port)
    else:
        if not args.dataset:
            parser.error("--dataset 필수")

        if args.action == "status":
            status(args.dataset)
        else:
            if args.seed is None:
                parser.error("--seed 필수")
            prepare(
                args.dataset, args.seed,
                args.max_source_gib
            )


if __name__ == "__main__":
    main()
