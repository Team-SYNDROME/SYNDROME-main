"""Execute one POI job with logging and process cleanup."""

import os
import shlex
import signal
import subprocess
import time
from pathlib import Path

from poi_resource_guard import check_resources

ROOT = Path("/mnt/ssd4t/swupbl")


def run_job(job, artifact, team):
    check_resources()

    artifact = Path(artifact)

    if artifact.is_symlink():
        raise RuntimeError("CRITICAL: 산출물 심볼릭 링크 거부")

    if artifact.exists():
        if not artifact.is_dir():
            raise RuntimeError("CRITICAL: 산출물 디렉터리 오류")
        if job["strategy"] == "binary":
            raise RuntimeError(
                "CRITICAL: Binary 신규 실행에 기존 산출물 존재"
            )
    elif job["strategy"] != "binary":
        raise RuntimeError(
            "CACHE_REQUIRED: 상위 VELOX 산출물 없음"
        )

    if team not in ("member1", "member2", "member3", "member4"):
        raise ValueError("Invalid team")

    code_dir = Path(job["code_dir"])
    command = job["command"]

    if not code_dir.is_dir():
        raise FileNotFoundError(code_dir)

    if not isinstance(command, list) or not command:
        raise ValueError("Invalid command")

    if job["strategy"] == "binary":
        artifact.parent.mkdir(parents=True, exist_ok=True)
        artifact.mkdir(exist_ok=False)

    log_path = artifact / (
        f"runner_seed{job['seed']}_{job['strategy']}.log"
    )

    if log_path.exists() or log_path.is_symlink():
        raise RuntimeError(
            f"CRITICAL: 기존 실행 로그 덮어쓰기 금지: {log_path}"
        )
    exp = (
        f"poi_{job['dataset'].lower()}_"
        f"seed{job['seed']}_{job['strategy']}"
    )

    conda_script = ROOT / "miniforge3/etc/profile.d/conda.sh"
    team_script = ROOT / f"scripts/env-{team}.sh"
    common_script = ROOT / "scripts/pids-common.sh"

    for path in (conda_script, team_script, common_script):
        if not path.is_file():
            raise FileNotFoundError(path)

    shell_script = "\n".join([
        "set -euo pipefail",
        f"source {shlex.quote(str(conda_script))}",
        "conda activate pids",
        f"source {shlex.quote(str(team_script))}",
        f"source {shlex.quote(str(common_script))}",
        f"cd {shlex.quote(str(code_dir))}",
        f"export PIDS_ARTIFACT_DIR={shlex.quote(str(artifact))}",
        f"export EXP={shlex.quote(exp)}",
        "pids " + shlex.join(command),
    ])

    start = time.monotonic()

    with log_path.open("x", encoding="utf-8") as log:
        proc = subprocess.Popen(
            ["bash", "-c", shell_script],
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )

        try:
            return_code = proc.wait()
        except KeyboardInterrupt:
            os.killpg(proc.pid, signal.SIGTERM)

            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()

            raise

    duration = time.monotonic() - start

    result = {
        "dataset": job["dataset"],
        "seed": job["seed"],
        "strategy": job["strategy"],
        "return_code": return_code,
        "duration_seconds": round(duration, 2),
        "log_path": str(log_path),
        "artifact": str(artifact),
    }

    if return_code != 0:
        raise RuntimeError(
            f"JOB_FAILED: 종료 코드 {return_code}, 로그: {log_path}"
        )

    return result
