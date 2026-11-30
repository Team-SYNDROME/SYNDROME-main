#!/usr/bin/env python3
"""PIDSMaker subprocess execution and logging."""

import subprocess
import time
from pathlib import Path

from execution import build_execution_script
from dataset_code import code_dir
from resource_guard import check_resources
from log_validator import validate_run_log
from peak_ram import PeakRAMMonitor
from error_policy import JobFailed, CriticalFailure
from combined_metrics import collect_combined_metrics
from metrics_csv import save_seed_metrics


def run_job(team, job, artifact, experiment_name):
    # Never start training without sufficient resources.
    check_resources()

    artifact = Path(artifact)
    if artifact.exists():
        raise CriticalFailure(
            f"CRITICAL: 기존 산출물 경로가 존재합니다: {artifact}"
        )

    script = build_execution_script(
        team, job, artifact, experiment_name
    )

    artifact.mkdir(parents=True, exist_ok=False)
    log_path = artifact / "runner.log"

    print(
        f"START: {job['dataset']} "
        f"{job['condition']} Seed {job['seed']}",
        flush=True,
    )

    start = time.monotonic()

    with log_path.open("w", encoding="utf-8") as log:
        proc = subprocess.Popen(
            ["bash", "-c", script],
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        monitor = PeakRAMMonitor(proc.pid)
        monitor.start()
        try:
            return_code = proc.wait()
        except KeyboardInterrupt:
            # Do not leave a detached training process running.
            import os
            import signal

            os.killpg(proc.pid, signal.SIGTERM)
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()
            raise
        finally:
            ram_metrics = monitor.stop()

    duration = time.monotonic() - start

    print(
        f"PEAK RAM: {ram_metrics['peak_ram_gib']:.3f} GiB "
        f"({ram_metrics['ram_samples']} samples)",
        flush=True,
    )

    print(f"EXIT CODE: {return_code}", flush=True)
    print(f"DURATION: {duration:.1f} seconds", flush=True)
    print(f"LOG: {log_path}", flush=True)

    if return_code != 0:
        raise JobFailed(
            f"JOB_FAILED: PIDSMaker 종료 코드 {return_code}. "
            f"로그: {log_path}"
        )

    log_result = validate_run_log(artifact, experiment_name)

    run_log = artifact / "logs" / f"{experiment_name}.log"

    metrics = collect_combined_metrics(
        artifact, job["dataset"], run_log
    )

    revision = subprocess.check_output(
        [
            "git", "-C",
            str(code_dir(job["dataset"])),
            "rev-parse", "HEAD"
        ],
        text=True,
    ).strip()

    metrics.update(ram_metrics)

    if metrics["ram_samples"] < 1:
        raise RuntimeError(
            "CRITICAL: Peak RAM 측정 샘플 없음"
        )

    metrics_path = artifact / "seed_metrics.csv"

    save_seed_metrics(
        metrics_path, job, revision, metrics
    )

    print(f"METRICS SAVED: {metrics_path}", flush=True)

    return {
        "metrics_path": str(metrics_path),
        **ram_metrics,
        "return_code": return_code,
        "duration_seconds": duration,
        "log_path": str(log_path),
        "artifact": str(artifact),
        "completion_log": log_result,
    }


if __name__ == "__main__":
    print("PROCESS RUNNER MODULE READY")
    print("실제 실험은 실행하지 않았습니다.")
