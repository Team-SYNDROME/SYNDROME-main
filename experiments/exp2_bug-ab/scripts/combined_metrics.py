#!/usr/bin/env python3
"""Combine VELOX detection and DEPIMPACT tracing metrics."""

from error_policy import JobFailed, CriticalFailure

import re
from pathlib import Path

from detection_metrics import extract_detection_metrics
from tracing_metrics import extract_tracing_metrics


class CombinedMetricsError(JobFailed):
    pass


def get_triage_epoch(run_log):
    log_path = Path(run_log)

    if not log_path.is_file() or log_path.is_symlink():
        raise CombinedMetricsError("JOB_FAILED: Triage 로그 없음")

    pattern = re.compile(
        r"Best model epoch is model_epoch_(\d+)"
    )

    epochs = []

    with log_path.open(encoding="utf-8", errors="replace") as file:
        for line in file:
            match = pattern.search(line)
            if match:
                epochs.append(int(match.group(1)))

    if len(epochs) != 1:
        raise CombinedMetricsError(
            f"JOB_FAILED: Triage Epoch 기록 수 {len(epochs)}"
        )

    return epochs[0]


def collect_combined_metrics(artifact, dataset, run_log):
    detection = extract_detection_metrics(
        artifact, dataset, run_log
    )

    tracing = extract_tracing_metrics(run_log)
    triage_epoch = get_triage_epoch(run_log)

    if set(detection).intersection(tracing):
        raise CriticalFailure(
            "CRITICAL: 탐지·Tracing 지표 이름 충돌"
        )

    result = {
        **detection,
        **tracing,
        "triage_epoch": triage_epoch,
        "epoch_match": (
            detection["evaluation_epoch"] == triage_epoch
        ),
    }

    return result
