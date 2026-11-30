#!/usr/bin/env python3
"""SYN-DROME POI integrated management."""

import argparse
import hashlib
import json
import os
import shutil
import sys
import tarfile
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import yaml

from poi_calibration_review import review_calibration
from poi_calibration_guard import check_calibration
from poi_apply_calibration import replace_setting
from poi_recovery_audit import audit_state_file
from poi_timing_summary import summarize_actual
from poi_resource_guard import check_resources
from poi_run_lock import acquire_poi_locks

ROOT = Path("/mnt/ssd4t/swupbl")
EXPERIMENTS = ROOT / "experiments/poi"
SCRIPTS = ROOT / "scripts/poi"
DATASETS = {
    "CADETS_E3": "cadets",
    "THEIA_E3": "theia",
    "CLEARSCOPE_E3": "clearscope",
}
SEEDS = range(5)
STRATEGIES = ("binary", "topk", "dynamic")
SHA = "438a05a7c55256f639e5b5945cf4828fe3ee078e"


def digest(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def write_new_json(path, data):
    path = Path(path)
    if path.exists() or path.is_symlink():
        raise RuntimeError(f"기존 파일 덮어쓰기 금지: {path}")
    with path.open("x", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")
        f.flush()
        os.fsync(f.fileno())


def safe_write_existing(path, content):
    path = Path(path)
    if path.is_symlink() or not path.is_file():
        raise RuntimeError(f"설정 파일 이상: {path}")

    fd, name = tempfile.mkstemp(
        prefix=".poi-config-", dir=path.parent
    )
    temp = Path(name)

    try:
        os.chmod(temp, path.stat().st_mode & 0o777)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def config_updates(dataset, k, alpha):
    if dataset not in DATASETS:
        raise ValueError("Invalid dataset")
    updates = []
    for dataset in (DATASETS[dataset],):
        for strategy in ("topk", "dynamic"):
            path = (
                ROOT / f"pidsmaker-poi-{dataset}"
                / "config"
                / f"velox_poi_{strategy}.yml"
            )
            if path.is_symlink() or not path.is_file():
                raise RuntimeError(f"설정 파일 없음: {path}")

            original = path.read_text(encoding="utf-8")
            current = yaml.safe_load(original)
            settings = current["triage"]["depimpact"]

            if settings["poi_mode"] != strategy:
                raise RuntimeError(f"전략 설정 불일치: {path}")

            updated = replace_setting(original, "poi_k", k)
            updated = replace_setting(
                updated, "poi_alpha", alpha
            )

            parsed = yaml.safe_load(updated)
            new = parsed["triage"]["depimpact"]
            if new["poi_k"] != k or abs(
                float(new["poi_alpha"]) - alpha
            ) > 1e-12:
                raise RuntimeError(f"YAML 검증 실패: {path}")

            updates.append((path, original, updated))
    return updates


def approve(dataset):
    if dataset not in DATASETS:
        raise ValueError("Invalid dataset")
    base = EXPERIMENTS / DATASETS[dataset]
    calibration = base / "calibration_final.json"
    approval = base / "calibration_approval.json"

    report = review_calibration(base)
    data = json.loads(calibration.read_text(encoding="utf-8"))

    if (
        data.get("dataset") != dataset
        or data.get("source_split") != "validation"
        or data.get("status") != "CALIBRATED_PENDING_REVIEW"
        or set(data.get("seeds", {}))
           != {str(i) for i in SEEDS}
    ):
        raise RuntimeError(
            "5-Seed Validation 보정 결과 검증 실패"
        )

    if approval.exists() or approval.is_symlink():
        raise RuntimeError("기존 승인 파일이 존재합니다")

    updates = config_updates(dataset, report["k"], report["alpha"])

    print("\n[승인 대상]")
    print("K:", report["k"])
    print("alpha:", report["alpha"])
    print("epoch:", report["epoch"])
    print("파일:", len(updates), "개")
    print("SHA-256:", report["calibration_sha256"])

    token = (
        f"APPROVE K={report['k']} "
        f"alpha={report['alpha']}"
    )

    if input(f"\n최종 승인 ({token}): ").strip() != token:
        print("승인 취소. 파일 변경 없음.")
        return

    # 기존 설정 원본을 별도 디렉터리에 보관
    backup = base / (
        "config-backup-"
        + report["calibration_sha256"][:12]
    )
    backup.mkdir(exist_ok=False)

    originals = {}
    wrote_approval = False

    try:
        for path, original, _ in updates:
            originals[path] = original
            copy = backup / (
                path.parent.parent.name + "-"
                + path.name
            )
            copy.write_text(original, encoding="utf-8")

        for path, _, updated in updates:
            safe_write_existing(path, updated)

        record = {
            "dataset": dataset,
            "approved": True,
            "calibration_sha256":
                report["calibration_sha256"],
            "k": report["k"],
            "alpha": report["alpha"],
            "epoch": report["epoch"],
            "approval_method":
                "EXPLICIT_OPERATOR_CONFIRMATION",
            "approved_at_utc":
                datetime.now(timezone.utc).isoformat(),
        }

        write_new_json(approval, record)
        wrote_approval = True

        # 해당 데이터셋 YAML 2개와 승인 해시 확인
        check_calibration(dataset)

    except BaseException:
        # 일반 예외와 키보드 중단에 대한 복구
        for path, original in originals.items():
            safe_write_existing(path, original)

        if wrote_approval:
            approval.unlink()

        print("[ROLLBACK] 기존 YAML 설정 복원")
        raise

    print("[PASS] K·alpha 승인 및 설정 적용 완료")
    print("원본 백업:", backup)


def audit(dataset):
    key = DATASETS[dataset]
    base = EXPERIMENTS / key

    print(f"\n===== {dataset} 종합 점검 =====")

    check_resources()
    print("[PASS] 시스템 자원 검사")

    state = audit_state_file(base / "state.jsonl")

    print("[STATE]", state["status"])
    for item in state["jobs"]:
        print(
            item["strategy"],
            "Seed", item["seed"],
            item["state"],
            item["action"],
        )

    if state["requires_review"]:
        print("[BLOCKED] 중단·실패 작업 검토 필요")

    timing = base / "timing_actual.jsonl"
    if timing.is_file() and not timing.is_symlink():
        summary = summarize_actual(timing, dataset)
        print("[TIMING]", summary["status"])
    else:
        print("[PENDING] 실측 실행시간 기록 없음")

    if dataset in DATASETS:
        try:
            check_calibration(dataset)
            print("[PASS] K·alpha 최종 승인 확인")
        except RuntimeError as exc:
            print("[CALIBRATION PENDING]", exc)

    return state


def backup_dataset(dataset):
    key = DATASETS[dataset]
    base = EXPERIMENTS / key

    if not base.is_dir() or base.is_symlink():
        raise RuntimeError("실험 디렉터리 없음")

    backup_root = EXPERIMENTS / "backups"
    backup_root.mkdir(exist_ok=True)

    stamp = datetime.now(timezone.utc).strftime(
        "%Y%m%dT%H%M%SZ"
    )

    archive = backup_root / f"{key}-{stamp}.tar.gz"
    manifest = backup_root / f"{key}-{stamp}.sha256.json"

    if archive.exists() or manifest.exists():
        raise RuntimeError("백업 파일 이름 중복")

    # 심볼릭 링크는 백업 대상으로 허용하지 않는다.
    for path in base.rglob("*"):
        if path.is_symlink():
            raise RuntimeError(
                f"백업 중단: 심볼릭 링크 {path}"
            )

    try:
        with tarfile.open(archive, "x:gz") as tar:
            tar.add(base, arcname=key, recursive=True)

        info = {
            "dataset": dataset,
            "archive": str(archive),
            "bytes": archive.stat().st_size,
            "sha256": digest(archive),
            "created_at_utc":
                datetime.now(timezone.utc).isoformat(),
        }

        write_new_json(manifest, info)

        if digest(archive) != info["sha256"]:
            raise RuntimeError("백업 SHA-256 검증 실패")

    except BaseException:
        if not manifest.exists():
            archive.unlink(missing_ok=True)
        raise

    print("[PASS] 백업 생성 및 SHA-256 검증")
    print("백업:", archive)
    print("검증 파일:", manifest)


def report_dataset(dataset):
    key = DATASETS[dataset]
    base = EXPERIMENTS / key

    report = {
        "dataset": dataset,
        "code_base": "PIDSMaker main",
        "base_commit_sha": SHA,
        "status": "PARTIAL",
        "strategies": list(STRATEGIES),
        "seeds": list(SEEDS),
        "timing": None,
        "metrics": {
            "status": "NOT_YET_VERIFIED",
            "reason": (
                "results.pth 내부 지표 구조와 "
                "실제 평가값 매핑 검증 필요"
            ),
        },
    }

    state = audit_state_file(base / "state.jsonl")
    report["recovery"] = state

    timing = base / "timing_actual.jsonl"
    if timing.is_file() and not timing.is_symlink():
        report["timing"] = summarize_actual(
            timing, dataset
        )

    if dataset in DATASETS:
        calibration = base / "calibration_final.json"
        if calibration.is_file() and not calibration.is_symlink():
            report["calibration_sha256"] = digest(calibration)

    reports_dir = base / "reports"
    reports_dir.mkdir(exist_ok=True)

    output = reports_dir / "poi_report.json"

    if output.exists() or output.is_symlink():
        raise RuntimeError(
            "기존 결과 보고서 보존: "
            "새 보고서 생성 전 검토 필요"
        )

    write_new_json(output, report)

    print("[PASS] 결과 보고서 생성:", output)
    print("[PENDING] 성능 지표는 실제 결과 검증 후 반영")


def selftest():
    import math

    assert set(DATASETS) == {
        "CADETS_E3", "THEIA_E3", "CLEARSCOPE_E3"
    }
    assert len(STRATEGIES) * len(tuple(SEEDS)) == 15
    print("[PASS] 3개 데이터셋 / 15개 작업 구성")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)

        sample = root / "sample.json"
        write_new_json(sample, {"test": True})

        assert json.loads(
            sample.read_text(encoding="utf-8")
        )["test"] is True

        try:
            write_new_json(sample, {"test": False})
        except RuntimeError:
            pass
        else:
            raise AssertionError("덮어쓰기 차단 실패")

        print("[PASS] 결과 파일 생성·덮어쓰기 차단")

        sample_config = root / "config.yml"
        sample_config.write_text(
            "poi_k: 1\npoi_alpha: 1.0\n",
            encoding="utf-8",
        )
        safe_write_existing(
            sample_config,
            "poi_k: 2\npoi_alpha: 0.92\n",
        )
        assert yaml.safe_load(
            sample_config.read_text(encoding="utf-8")
        )["poi_k"] == 2

        print("[PASS] 설정 변경 함수")

        value = digest(sample)
        assert len(value) == 64
        print("[PASS] SHA-256 계산")

        state = audit_state_file(root / "state.jsonl")
        assert state["status"] == "NEW"
        print("[PASS] 신규 작업 상태 확인")

    from poi_execution_gate import check_execution_gate
    result = check_execution_gate({
        "dataset": "CADETS_E3",
        "strategy": "binary",
        "seed": 0,
    })
    assert result["allowed"]
    print("[PASS] CADETS Binary 실행 허용 조건")

    print("\n===== 통합 관리 모듈 자체 테스트 통과 =====")
    print("실제 실험은 실행하지 않았습니다.")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "action",
        choices=("test", "audit", "approve",
                 "report", "backup"),
    )
    parser.add_argument(
        "--dataset",
        choices=DATASETS,
        default="CADETS_E3",
    )
    parser.add_argument(
        "--team",
        choices=("member1", "member2", "member3", "member4"),
        default="member1",
    )

    args = parser.parse_args()

    if args.action == "test":
        selftest()
        return

    if args.action == "approve":
        approve(args.dataset)
        return

    with acquire_poi_locks(args.team, args.dataset):
        if args.action == "audit":
            audit(args.dataset)
        elif args.action == "report":
            report_dataset(args.dataset)
        elif args.action == "backup":
            backup_dataset(args.dataset)


if __name__ == "__main__":
    main()
