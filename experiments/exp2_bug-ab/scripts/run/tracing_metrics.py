#!/usr/bin/env python3
"""Extract DEPIMPACT tracing metrics from PIDSMaker logs."""

from error_policy import JobFailed, CriticalFailure

import math
import re
from pathlib import Path

REQUIRED = (
    "precision", "recall", "fscore", "mcc",
    "tp", "fp", "tn", "fn", "fpr",
)

LINE_PATTERN = re.compile(
    r"^\s*(?:\d{4}-\d{2}-\d{2} "
    r"\d{2}:\d{2}:\d{2}\s+-\s+)?"
    r"([A-Za-z0-9_@()+.-]+):\s*"
    r"([-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?)\s*$"
)


class TracingMetricsError(JobFailed):
    pass


def extract_tracing_metrics(log_path):
    log_path = Path(log_path)

    if not log_path.is_file() or log_path.is_symlink():
        raise TracingMetricsError(
            f"JOB_FAILED: 유효한 Triage 로그 없음: {log_path}"
        )

    sections = []
    current = None

    with log_path.open(
        encoding="utf-8", errors="replace"
    ) as file:
        for line in file:
            if "After triage:" in line:
                current = {}
                sections.append(current)
                continue

            if current is None:
                continue

            match = LINE_PATTERN.match(line)
            if match:
                key, raw = match.groups()
                value = float(raw)
                if not math.isfinite(value):
                    raise TracingMetricsError(
                        f"JOB_FAILED: 비정상 지표 {key}={raw}"
                    )
                current[key] = value
            elif line.lstrip().startswith("wandb:"):
                continue
            elif current:
                current = None

    if len(sections) != 1:
        raise TracingMetricsError(
            f"JOB_FAILED: After triage 구간 수가 "
            f"{len(sections)}개입니다. 예상: 1개"
        )

    metrics = sections[0]
    missing = [key for key in REQUIRED if key not in metrics]

    if missing:
        raise TracingMetricsError(
            f"JOB_FAILED: Tracing 지표 누락: {missing}"
        )

    result = {
        "tracing_" + key: metrics[key]
        for key in REQUIRED
    }

    for key in ("tp", "fp", "tn", "fn"):
        value = result["tracing_" + key]
        if value < 0 or not value.is_integer():
            raise TracingMetricsError(
                f"JOB_FAILED: 잘못된 혼동행렬 값: {key}={value}"
            )
        result["tracing_" + key] = int(value)

    return result
