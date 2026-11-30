#!/usr/bin/env python3
"""Read and select VELOX detection statistics."""

from error_policy import JobFailed, CriticalFailure

import math
import re
from pathlib import Path

import torch

REQUIRED = (
    "adp_score", "discrimination",
    "precision", "recall", "fscore", "mcc",
    "tp", "fp", "tn", "fn", "fpr",
)


class DetectionMetricsError(JobFailed):
    pass


def extract_detection_metrics(artifact, dataset, run_log):
    artifact = Path(artifact).resolve()
    log_path = Path(run_log)

    if not log_path.is_file() or log_path.is_symlink():
        raise DetectionMetricsError("JOB_FAILED: 실행 로그 없음")

    paths = []
    for line in log_path.read_text(errors="replace").splitlines():
        if " - Task evaluation: " in line:
            raw = line.split(" - Task evaluation: ", 1)[1].strip()
            paths.append(Path(raw).resolve())

    if len(paths) != 1:
        raise DetectionMetricsError(
            f"JOB_FAILED: 평가 경로 기록 수 {len(paths)}"
        )

    evaluation_dir = paths[0]
    expected_root = artifact / "evaluation" / "evaluation"

    if not evaluation_dir.is_relative_to(expected_root):
        raise CriticalFailure(
            "CRITICAL: 평가 경로가 현재 산출물 밖에 있습니다"
        )

    if evaluation_dir.name != dataset:
        raise DetectionMetricsError(
            "JOB_FAILED: 평가 데이터셋 불일치"
        )

    stats_dir = evaluation_dir / "precision_recall_dir"
    if not stats_dir.is_dir() or stats_dir.is_symlink():
        raise DetectionMetricsError(
            "JOB_FAILED: 평가 통계 디렉터리 없음"
        )

    files = list(stats_dir.glob("stats_model_epoch_*.pth"))

    if not files:
        raise DetectionMetricsError(
            "JOB_FAILED: 평가 통계 파일 없음"
        )

    candidates = []

    for file in files:
        if file.is_symlink():
            raise CriticalFailure(
                f"CRITICAL: 심볼릭 링크 파일: {file}"
            )

        match = re.fullmatch(
            r"stats_model_epoch_(\d+)\.pth",
            file.name,
        )
        if not match:
            continue

        # Only load artifacts produced by our own trusted runs.
        stats = torch.load(
            file, map_location="cpu", weights_only=False
        )

        if not isinstance(stats, dict):
            raise DetectionMetricsError(
                f"JOB_FAILED: 통계 자료형 오류: {file}"
            )

        result = {}

        for key in REQUIRED:
            if key not in stats:
                raise DetectionMetricsError(
                    f"JOB_FAILED: 지표 누락: {key}"
                )

            try:
                value = float(stats[key])
            except (TypeError, ValueError) as exc:
                raise DetectionMetricsError(
                    f"JOB_FAILED: 지표 변환 실패: {key}"
                ) from exc

            if not math.isfinite(value):
                raise DetectionMetricsError(
                    f"JOB_FAILED: 비정상 지표: {key}"
                )

            result[key] = value

        for key in ("tp", "fp", "tn", "fn"):
            value = result[key]
            if value < 0 or not value.is_integer():
                raise DetectionMetricsError(
                    f"JOB_FAILED: 혼동행렬 오류: {key}"
                )
            result[key] = int(value)

        result["evaluation_epoch"] = int(match.group(1))
        candidates.append(result)

    if not candidates:
        raise DetectionMetricsError(
            "JOB_FAILED: 유효한 Epoch 없음"
        )

    epochs = [x["evaluation_epoch"] for x in candidates]
    if len(epochs) != len(set(epochs)):
        raise DetectionMetricsError(
            "JOB_FAILED: 중복 Epoch 발견"
        )

    best = max(
        candidates,
        key=lambda x: (
            x["adp_score"],
            x["discrimination"],
            -x["evaluation_epoch"],
        ),
    )

    return best
