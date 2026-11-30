#!/usr/bin/env python3
import argparse
import csv
import re
import statistics
import fcntl
import hashlib
import json
import math
import os
import signal
import subprocess
import sys
import tarfile
from pathlib import Path

ROOT = Path("/mnt/ssd4t/swupbl")
REPO = ROOT / "pidsmaker-cross-transfer"
BASE = ROOT / "experiments" / "cross-transfer"
PIN = "438a05a7c55256f639e5b5945cf4828fe3ee078e"
DATASETS = ("CADETS_E3", "THEIA_E3", "CLEARSCOPE_E3")
FIELDS = (
    ("학습률", "training.lr", float),
    ("Hidden 차원", "training.node_hid_dim", int),
    ("Output 차원", "training.node_out_dim", int),
    ("Embedding 차원", "featurization.emb_dim", int),
    ("Dropout", "training.encoder.dropout", float),
    ("Epoch 수", "training.num_epochs", int),
    ("Time window", "construction.time_window_size", int),
)

def git(*args):
    return subprocess.check_output(
        ["git", "-C", str(REPO), *args], text=True
    ).strip()

def write_json(path, data):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    os.replace(temp, path)

def digest(path):
    checksum = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            checksum.update(block)
    return checksum.hexdigest()

def command(target, seed, settings, artifact):
    return [
        sys.executable, "-m", "pidsmaker.main", "velox", target,
        *(f"--{key}={value}" for key, value in settings.items()),
        "--featurization.training_split=train",
        "--database_host=/mnt/ssd4t/swupbl/postgres-socket",
        "--database_port=55432", "--database_user=swupbl",
        "--database_password=",
        f"--featurization.seed={seed}", f"--training.seed={seed}",
        "--force_restart=featurization", f"--artifact_dir={artifact}",
        "--wandb", "--project=syndrome-tuning",
        f"--exp=cross_{artifact.parent.parent.parent.parent.name}"
        f"_to_{target}_{artifact.parent.parent.parent.name}_seed{seed}_{artifact.name}",
    ]

def evidence(attempt):
    markers = sorted(attempt.glob("evaluation/**/done.txt"))
    if not markers:
        raise RuntimeError("평가 완료 마커를 찾지 못했습니다")
    return {str(path.relative_to(attempt)): digest(path) for path in markers}

def selected_metrics(attempt):
    with (attempt / "runner.log").open(encoding="utf-8", errors="replace") as log:
        selected = [
            line.split("Best scores file:", 1)[1].strip()
            for line in log if "Best scores file:" in line
        ]
    if len(selected) != 1:
        raise RuntimeError("일반 VELOX 평가의 선택 결과를 하나로 확인할 수 없습니다")

    scores = Path(selected[0])
    match = re.search(r"model_epoch_(\d+)", scores.name)
    if not match:
        raise RuntimeError("선택된 Epoch를 평가 로그에서 확인할 수 없습니다")
    epoch = int(match.group(1))
    filename = f"stats_model_epoch_{epoch}.pth"
    matches = sorted(
        p for p in (attempt / "evaluation").rglob(filename)
        if p.is_file() and not p.is_symlink()
        and p.resolve().is_relative_to(attempt.resolve())
    )
    if len(matches) != 1:
        raise RuntimeError(f"선택된 지표 파일이 없거나 여러 개입니다: {filename}")

    import torch
    stats = torch.load(matches[0], map_location="cpu")
    if not isinstance(stats, dict):
        raise RuntimeError("평가 지표 파일의 형식이 올바르지 않습니다")

    metrics = {}
    for key, value in stats.items():
        if not isinstance(key, str) or key == "epoch" or isinstance(value, (bool, str, bytes)):
            continue
        if getattr(value, "ndim", 0) != 0:
            continue
        try:
            numeric = float(value)
        except (TypeError, ValueError, OverflowError):
            continue
        if math.isfinite(numeric):
            metrics[key] = numeric
    if not {"adp_score", "discrimination"} <= metrics.keys():
        raise RuntimeError("ADP 또는 discrimination 지표가 없거나 유한하지 않습니다")
    return {
        "epoch": epoch,
        "stats_file": str(matches[0].relative_to(attempt)),
        "stats_sha256": digest(matches[0]),
        "metrics": metrics,
    }

def write_csv(path, fields, rows):
    temp = path.with_suffix(".csv.tmp")
    with temp.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    os.replace(temp, path)

def summarize(combo, source, target, records):
    if [record["seed"] for record in records] != list(range(5)):
        raise RuntimeError("집계에는 Seed 0~4가 각각 한 번 필요합니다")
    keys = sorted(set().union(*(record["metrics"] for record in records)))
    write_csv(
        combo / "seed_metrics.csv",
        ["source", "target", "seed", "epoch", *keys],
        [
            {"source": source, "target": target, "seed": record["seed"],
             "epoch": record["epoch"], **record["metrics"]}
            for record in records
        ],
    )
    rows = []
    for key in keys:
        values = [record["metrics"][key] for record in records if key in record["metrics"]]
        rows.append({
            "source": source, "target": target, "metric": key,
            "n": len(values),
            "mean": statistics.mean(values) if len(values) == 5 else "",
            "sample_std": statistics.stdev(values) if len(values) == 5 else "",
        })
    write_csv(
        combo / "metrics_summary.csv",
        ["source", "target", "metric", "n", "mean", "sample_std"],
        rows,
    )

def run_seed(seed_dir, target, seed, settings):
    seed_dir.mkdir(exist_ok=True)
    done = seed_dir / "completed.json"
    if done.exists():
        record = json.loads(done.read_text(encoding="utf-8"))
        attempt = seed_dir / record["attempt"]
        if evidence(attempt) != record["evaluation_markers"]:
            raise RuntimeError("기존 평가 완료 마커가 변경됐습니다")
        if record.get("target") != target or record.get("seed") != seed:
            raise RuntimeError("기존 완료 기록의 대상 또는 Seed가 다릅니다")
        selected = selected_metrics(attempt)
        if any(record.get(key) != value for key, value in selected.items()):
            raise RuntimeError("기존 평가 지표 또는 체크섬이 다릅니다")
        print(f"SKIP {target} Seed {seed}", flush=True)
        return record

    number = 1
    while (seed_dir / f"attempt-{number:03}").exists():
        number += 1
    attempt = seed_dir / f"attempt-{number:03}"
    attempt.mkdir()
    print(f"START {target} Seed {seed} | {attempt}", flush=True)
    env = os.environ.copy()
    for key in ("PIDS_TEAM_MEMBER", "PIDS_ARTIFACT_DIR", "PIDS_CODE_DIR",
                "WANDB_DIR", "WANDB_ENTITY", "WANDB_PROJECT", "PYTHONPATH"):
        env.pop(key, None)
    with (attempt / "runner.log").open("wb") as log:
        proc = subprocess.Popen(
            command(target, seed, settings, attempt),
            cwd=REPO, env=env, stdout=log, stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        try:
            code = proc.wait()
        except KeyboardInterrupt:
            try:
                os.killpg(proc.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()
            raise
    if code != 0:
        raise RuntimeError(f"PIDSMaker 종료 코드 {code} | {attempt / 'runner.log'}")
    record = {
        "target": target, "seed": seed, "attempt": attempt.name,
        "evaluation_markers": evidence(attempt),
        **selected_metrics(attempt),
    }
    write_json(done, record)
    return record

def backup(combo, destination, name, records):
    destination.mkdir(parents=True, exist_ok=True)
    archive = destination / f"{name}.tar.gz"
    checksum = destination / f"{name}.tar.gz.sha256"
    if archive.exists() and checksum.exists():
        expected = f"{digest(archive)}  {archive.name}\n"
        if checksum.read_text(encoding="ascii") == expected:
            print(f"BACKUP VERIFIED {archive}", flush=True)
            return
    temp = archive.with_suffix(".partial")
    with tarfile.open(temp, "w:gz") as output:
        for filename in ("seed_manifest.json", "seed_metrics.csv", "metrics_summary.csv"):
            output.add(combo / filename, arcname=f"{name}/{filename}")
        for record in records:
            seed = record["seed"]
            seed_path = combo / f"seed_{seed}"
            attempt = seed_path / record["attempt"]
            output.add(seed_path / "completed.json",
                       arcname=f"{name}/seed_{seed}/completed.json")
            output.add(attempt, arcname=f"{name}/seed_{seed}/{attempt.name}")
    value = digest(temp)
    os.replace(temp, archive)
    temp_checksum = checksum.with_suffix(".partial")
    temp_checksum.write_text(f"{value}  {archive.name}\n", encoding="ascii")
    os.replace(temp_checksum, checksum)
    print(f"BACKUP READY {archive}", flush=True)

def backup_source(run_root, source, run_id, completed_targets):
    destination = BASE / "backups"
    destination.mkdir(parents=True, exist_ok=True)
    name = f"{source}-ALL-{run_id}"
    archive = destination / f"{name}.tar.gz"
    checksum = destination / f"{name}.tar.gz.sha256"
    if archive.is_file() and checksum.is_file():
        expected = f"{digest(archive)}  {archive.name}\n"
        if checksum.read_text(encoding="ascii") == expected:
            print(f"BACKUP VERIFIED {archive}", flush=True)
            return
    temp = destination / f".{name}.tar.gz.partial"
    temp_checksum = destination / f".{name}.sha256.partial"
    try:
        with tarfile.open(temp, "w:gz") as output:
            output.add(run_root / "settings.json", arcname=f"{name}/settings.json")
            for target, records in completed_targets.items():
                combo = run_root / target
                prefix = f"{name}/{target}"
                for filename in ("seed_manifest.json", "seed_metrics.csv", "metrics_summary.csv"):
                    output.add(combo / filename, arcname=f"{prefix}/{filename}")
                for record in records:
                    seed_path = combo / f"seed_{record['seed']}"
                    seed_prefix = f"{prefix}/{seed_path.name}"
                    output.add(seed_path / "completed.json", arcname=f"{seed_prefix}/completed.json")
                    attempt = seed_path / record["attempt"]
                    output.add(attempt, arcname=f"{seed_prefix}/{attempt.name}")
        value = digest(temp)
        temp_checksum.write_text(f"{value}  {archive.name}\n", encoding="ascii")
        checksum.unlink(missing_ok=True)
        os.replace(temp, archive)
        os.replace(temp_checksum, checksum)
    finally:
        temp.unlink(missing_ok=True)
        temp_checksum.unlink(missing_ok=True)
    print(f"BACKUP READY {archive}", flush=True)


def main():
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--execute", action="store_true")
    mode.add_argument("--pilot", action="store_true")
    args = parser.parse_args()
    if git("rev-parse", "HEAD") != PIN or git("status", "--porcelain", "-uno"):
        raise SystemExit("공식 고정 커밋과 추적 파일 상태를 확인하세요.")

    for number, dataset in enumerate(DATASETS, 1):
        print(f"{number}. {dataset}")
    choice = input("실험을 시작할 데이터셋 번호: ").strip()
    if choice not in ("1", "2", "3"):
        raise SystemExit("출처는 1, 2, 3 중에서 선택하세요.")
    source = DATASETS[int(choice) - 1]
    targets = (source,) + tuple(target for target in DATASETS if target != source)
    settings = {}
    for label, key, convert in FIELDS:
        try:
            value = convert(input(f"{label}: ").strip())
            if not math.isfinite(value) or not (
                0 <= value < 1 if key.endswith(".dropout") else value > 0
            ):
                raise ValueError
        except ValueError:
            raise SystemExit(f"잘못된 입력: {label}")
        settings[key] = value

    identity = {"commit": PIN, "source": source, "settings": settings}
    run_id = hashlib.sha256(
        json.dumps(identity, sort_keys=True).encode()
    ).hexdigest()[:16]
    run_root = (BASE / "pilots" if args.pilot else BASE) / source / run_id
    for target in (source,) if args.pilot else targets:
        for seed in range(1 if args.pilot else 5):
            print(f"{source} -> {target} | Seed {seed}")
    print(f"실행 ID: {run_id}\n결과 경로: {run_root}")

    # Validate the generated options with the same parser the official entry
    # point calls. This step imports configuration only.
    probe = command(targets[0], 0, settings, run_root / "parser-check")
    subprocess.run(
        [sys.executable, "-c",
         "from pidsmaker.config import get_runtime_required_args; "
         "a, unknown = get_runtime_required_args(return_unknown_args=True); "
         "assert not unknown, unknown; "
         "assert not a.from_weights and a.tuning_mode == 'none'",
         *probe[3:]],
        cwd=REPO, check=True,
    )
    print("공식 인자 파싱 통과")
    if not (args.execute or args.pilot) or input("실제 학습 시작 [y/N]: ").strip().lower() != "y":
        return 0

    BASE.mkdir(parents=True, exist_ok=True)
    with (BASE / ".execution.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit("다른 교차 전이 실행이 진행 중입니다.")
        run_root.mkdir(parents=True, exist_ok=True)
        write_json(run_root / "settings.json", identity)
        if args.pilot:
            combo = run_root / source
            combo.mkdir(exist_ok=True)
            record = run_seed(combo / "seed_0", source, 0, settings)
            print(
                f"파일럿 통과: {source} Seed 0 | Epoch {record['epoch']} | "
                f"ADP {record['metrics']['adp_score']} | "
                f"discrimination {record['metrics']['discrimination']}",
                flush=True,
            )
            return 0
        failed = False
        completed_targets = {}
        for target in targets:
            combo = run_root / target
            combo.mkdir(exist_ok=True)
            records = []
            for seed in range(5):
                try:
                    records.append(run_seed(combo / f"seed_{seed}", target, seed, settings))
                except RuntimeError as exc:
                    failed = True
                    print(f"JOB_FAILED {target} Seed {seed}: {exc}", flush=True)
                    break
            if len(records) != 5:
                continue
            summarize(combo, source, target, records)
            write_json(combo / "seed_manifest.json", {**identity, "seeds": records})
            completed_targets[target] = records

        if set(completed_targets) == set(targets):
            try:
                backup_source(run_root, source, run_id, completed_targets)
            except (OSError, tarfile.TarError) as exc:
                failed = True
                print(f"BACKUP_PENDING {source}: {exc}", flush=True)
        else:
            print(f"백업 대기: 대상 {len(completed_targets)}/3 완료", flush=True)
        return int(failed)

if __name__ == "__main__":
    raise SystemExit(main())
