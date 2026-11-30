#!/usr/bin/env python3
"""Explicit, conservative recovery for interrupted POI jobs."""

import os
import re
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from poi_job_controller import job_fingerprint
from poi_run_state import append_state, latest_states
from poi_exact_paths import expected_paths

RETRYABLE = {"INTERRUPTED", "JOB_FAILED"}


def prepare_retry(job, state_file, *, path_resolver=expected_paths):
    """Called only while the dataset/team execution locks are held."""

    state_file = Path(state_file)
    base = state_file.parent.resolve()
    seed = int(job["seed"])
    strategy = job["strategy"]

    if strategy not in ("binary", "topk", "dynamic"):
        raise RuntimeError("CRITICAL: 알 수 없는 전략")

    artifact = Path(job["artifact_dir"])
    expected = base / f"seed_{seed}"

    if artifact.absolute() != expected.absolute():
        raise RuntimeError("CRITICAL: Seed 경로 불일치")

    key = (job["dataset"], seed, strategy)
    states = latest_states(state_file)
    previous = states.get(key)

    if previous is None:
        raise RuntimeError("RECOVERY_NOT_REQUIRED: 이전 실행 없음")

    state = previous["state"]

    if state not in RETRYABLE:
        raise RuntimeError(
            f"RECOVERY_BLOCKED: {state} 상태는 재시도 승인 불가"
        )

    detail = previous.get("detail") or {}

    if detail.get("fingerprint") != job_fingerprint(job):
        raise RuntimeError(
            "CRITICAL: 이전 실행과 현재 실행 설정 불일치"
        )

    if detail.get("artifact") != str(artifact):
        raise RuntimeError(
            "CRITICAL: 이전 실행 산출물 경로 불일치"
        )

    if strategy == "binary":
        # A later completed strategy makes whole-seed restart unsafe.
        for other in ("topk", "dynamic"):
            record = states.get((job["dataset"], seed, other))
            if record and record["state"] == "COMPLETED":
                raise RuntimeError(
                    "CRITICAL: 후속 전략 완료 결과 존재. "
                    "Binary 전체 재시도 금지"
                )

    # Exact path is derived from PIDSMaker's own configuration.
    paths = path_resolver(job)

    targets = []

    if strategy == "binary":
        if artifact.exists() or artifact.is_symlink():
            targets.append((artifact, "seed_original"))
    else:
        # Upstream VELOX caches must not be moved.
        triage = Path(paths["triage"])

        if triage.is_symlink():
            raise RuntimeError("CRITICAL: Triage 심볼릭 링크")

        if not triage.resolve().is_relative_to(base):
            raise RuntimeError("CRITICAL: Triage가 실험 루트 외부")

        if triage.exists():
            targets.append((triage, "triage_original"))

        log = artifact / f"runner_seed{seed}_{strategy}.log"

        if log.exists() or log.is_symlink():
            targets.append((log, "runner_original.log"))

    for source, _ in targets:
        if source.is_symlink():
            raise RuntimeError(
                f"CRITICAL: 복구 대상 심볼릭 링크: {source}"
            )
        if not source.resolve().is_relative_to(base):
            raise RuntimeError(
                "CRITICAL: 복구 대상이 데이터셋 외부"
            )

    archive_root = base / ".recovery-archive"

    if archive_root.is_symlink():
        raise RuntimeError(
            "CRITICAL: 복구 보관 디렉터리 심볼릭 링크"
        )

    stamp = datetime.now(timezone.utc).strftime(
        "%Y%m%dT%H%M%S%fZ"
    )

    archive = (
        archive_root / f"seed_{seed}"
        / f"{strategy}-{stamp}"
    )

    archive.mkdir(parents=True, exist_ok=False)
    moved = []

    try:
        for source, name in targets:
            target = archive / name
            source.rename(target)
            moved.append((source, target))

        append_state(
            state_file,
            job,
            "RETRY_APPROVED",
            {
                "fingerprint": job_fingerprint(job),
                "artifact": str(artifact),
                "previous_state": state,
                "recovery_archive": str(archive),
                "method": "EXPLICIT_APPROVAL_AND_QUARANTINE",
            },
        )

    except BaseException:
        for source, target in reversed(moved):
            if target.exists() and not source.exists():
                target.rename(source)
        raise

    print(
        f"[RETRY_APPROVED] {job['dataset']} "
        f"{strategy} Seed {seed}"
    )
    print("[PRESERVED]", archive)

    return archive


def test():
    from unittest.mock import patch
    from poi_recovery_audit import audit_state_file

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        base = root / "cadets"
        base.mkdir()

        artifact = base / "seed_0"
        artifact.mkdir()
        (artifact / "partial.txt").write_text("partial")

        state = base / "state.jsonl"

        job = {
            "dataset": "CADETS_E3",
            "seed": 0,
            "strategy": "binary",
            "artifact_dir": str(artifact),
            "code_dir": "/test/pidsmaker-poi-cadets",
            "command": ["python", "-m", "pidsmaker.main"],
        }

        append_state(
            state, job, "INTERRUPTED",
            {
                "fingerprint": job_fingerprint(job),
                "artifact": str(artifact),
            },
        )

        archive = prepare_retry(
            job, state,
            path_resolver=lambda j: {"triage": base / "unused"},
        )

        assert not artifact.exists()
        assert (archive / "seed_original" / "partial.txt").is_file()

        latest = latest_states(state)
        assert latest[
            ("CADETS_E3", 0, "binary")
        ]["state"] == "RETRY_APPROVED"

        assert not audit_state_file(state)["requires_review"]

        try:
            prepare_retry(
                job, state,
                path_resolver=lambda j: {"triage": base / "unused"},
            )
        except RuntimeError:
            pass
        else:
            raise AssertionError("중복 복구 승인 차단 실패")

    print("PASS: 중단 상태 확인")
    print("PASS: 기존 산출물 보관")
    print("PASS: 재실행 승인 상태 기록")
    print("PASS: 승인 후 재개 차단 해제")
    print("PASS: 중복 승인 방지")
    print("PASS: 실제 학습 미실행")


if __name__ == "__main__":
    test()
