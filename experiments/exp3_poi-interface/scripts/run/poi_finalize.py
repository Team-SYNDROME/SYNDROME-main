#!/usr/bin/env python3
"""SYN-DROME POI final integration: safe, non-destructive validation."""

import argparse
import csv
import hashlib
import json
import os
import shutil
import tarfile
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from poi_command import build_command
from poi_exact_paths import expected_paths, TASKS
from poi_recovery_audit import audit_state_file
from poi_timing_summary import summarize_actual
from poi_run_lock import acquire_poi_locks
from poi_resource_guard import check_resources

ROOT = Path("/mnt/ssd4t/swupbl")
EXPS = ROOT / "experiments/poi"
NAMES = {
    "CADETS_E3": "cadets",
    "THEIA_E3": "theia",
    "CLEARSCOPE_E3": "clearscope",
}
STRATEGIES = ("binary", "topk", "dynamic")
SEEDS = range(5)
SHA = "438a05a7c55256f639e5b5945cf4828fe3ee078e"

# 테스트 전용 값. THEIA/CLEARSCOPE 실제 튜닝값으로 사용하지 않는다.
TEST_PARAMS = {
    "lr": 0.001,
    "hid": 320,
    "out_dim": 320,
    "emb_dim": 256,
    "dropout": 0.3,
    "epochs": 12,
    "time_window": 600,
}


def checksum(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def now():
    return datetime.now(timezone.utc).isoformat()


def write_json(path, data):
    path = Path(path)
    if path.exists() or path.is_symlink():
        raise RuntimeError("기존 파일 덮어쓰기 금지: " + str(path))

    with path.open("x", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")
        f.flush()
        os.fsync(f.fileno())


def assert_safe_file(path, root):
    path = Path(path)
    root = Path(root).resolve()

    if path.is_symlink() or not path.is_file():
        raise RuntimeError("파일 누락 또는 링크: " + str(path))

    if not path.resolve().is_relative_to(root):
        raise RuntimeError("루트 외부 파일: " + str(path))

    return path


def make_job(dataset, strategy, seed, params):
    name = NAMES[dataset]
    job = {
        "dataset": dataset,
        "strategy": strategy,
        "seed": seed,
        "artifact_dir": str(EXPS / name / f"seed_{seed}"),
    }
    code, command = build_command(job, params)
    job["code_dir"] = str(code)
    job["command"] = command
    return job


def check_cache_design(dataset, params):
    report = {}

    for seed in SEEDS:
        paths = {}
        for strategy in STRATEGIES:
            job = make_job(dataset, strategy, seed, params)
            paths[strategy] = expected_paths(job)

        for task in TASKS[:-1]:
            if len({
                str(paths[s][task]) for s in STRATEGIES
            }) != 1:
                raise RuntimeError(
                    f"CRITICAL: {dataset} Seed {seed} {task} 캐시 불일치"
                )

        if len({
            str(paths[s]["triage"]) for s in STRATEGIES
        }) != 3:
            raise RuntimeError(
                f"CRITICAL: {dataset} Seed {seed} Triage 충돌"
            )

        report[str(seed)] = "PASS"

    return report


def inspect_results(dataset, params):
    """
    Verify exact configured paths.
    Never deserialize an unverified .pth file.
    """
    base = EXPS / NAMES[dataset]
    rows = []
    manifests = []

    for strategy in STRATEGIES:
        for seed in SEEDS:
            job = make_job(dataset, strategy, seed, params)
            paths = expected_paths(job)
            triage = paths["triage"]
            result = triage / "tracing_graphs" / "results.pth"
            done = triage / "done.txt"

            row = {
                "dataset": dataset,
                "strategy": strategy,
                "seed": seed,
                "status": "PENDING",
                "result_path": str(result),
                "result_sha256": "",
                "result_bytes": "",
            }

            if done.is_file() and result.is_file():
                assert_safe_file(done, base)
                assert_safe_file(result, base)

                if result.stat().st_size <= 0:
                    raise RuntimeError(
                        f"CRITICAL: 빈 결과 파일: {result}"
                    )

                row["status"] = "FILE_VERIFIED"
                row["result_sha256"] = checksum(result)
                row["result_bytes"] = result.stat().st_size

                manifests.append({
                    "strategy": strategy,
                    "seed": seed,
                    "file": str(result),
                    "sha256": row["result_sha256"],
                    "bytes": row["result_bytes"],
                })

            rows.append(row)

    return rows, manifests


def verify_recovery(dataset):
    base = EXPS / NAMES[dataset]
    result = audit_state_file(base / "state.jsonl")

    if result["requires_review"]:
        print(
            "[RECOVERY BLOCKED] 중단 또는 실패 기록이 있습니다. "
            "기존 산출물을 삭제하거나 자동 재실행하지 않습니다."
        )

    return result


def timing_report(dataset):
    path = EXPS / NAMES[dataset] / "timing_actual.jsonl"

    if not path.exists():
        return {
            "status": "PENDING",
            "reason": "실측 실행시간 파일 없음",
        }

    return summarize_actual(path, dataset)


def metrics_status():
    # results.pth의 내부 구조를 아직 검증하지 않았으므로
    # 수치 추출 완료를 허위로 표시하지 않는다.
    return {
        "status": "PENDING_SCHEMA_VERIFICATION",
        "poi_count": None,
        "precision": None,
        "recall": None,
        "f1": None,
        "triage_metrics": None,
        "reason": (
            "PIDSMaker results.pth 내부의 지표 키, "
            "집계 단위 및 라벨 기준 검증 필요"
        ),
    }


def report(dataset, params, output_root):
    base = EXPS / NAMES[dataset]
    output_root = Path(output_root)
    output_root.mkdir(parents=True, exist_ok=True)

    resource = check_resources()
    cache = check_cache_design(dataset, params)
    recovery = verify_recovery(dataset)
    timing = timing_report(dataset)
    rows, manifest = inspect_results(dataset, params)

    verified = sum(
        r["status"] == "FILE_VERIFIED" for r in rows
    )

    result = {
        "dataset": dataset,
        "source": "PIDSMaker main",
        "pinned_main_sha": SHA,
        "created_at_utc": now(),
        "status": (
            "ARTIFACTS_PRESENT_PENDING_METRICS"
            if verified == 15 and not recovery["requires_review"]
            else "PARTIAL"
        ),
        "verified_result_files": verified,
        "expected_result_files": 15,
        "resource_check": "PASS",
        "cache_design": cache,
        "recovery": recovery,
        "timing": timing,
        "metrics": metrics_status(),
        "files": manifest,
        "limitations": [
            "실제 Triage 성능 지표 추출 미검증",
            "실제 중단 작업의 자동 복구 미검증",
            "실제 PIDSMaker 전체 학습 실행 미검증",
        ],
    }

    write_json(output_root / "report.json", result)

    with (output_root / "result_inventory.csv").open(
        "x", newline="", encoding="utf-8-sig"
    ) as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)

    guide = f"""# SYN-DROME POI 실험 가이드

## 연구 기준
- PIDSMaker 공식 main 기반
- 고정 커밋: {SHA}
- 데이터셋: {dataset}
- Seed: 0~4
- 전략 순서: Binary → Top-k → Dynamic

## 실험 흐름
1. 팀원 및 데이터셋 선택
2. 확정된 하이퍼파라미터 입력
3. 실행 잠금 및 SSD/RAM/GPU 자원 검사
4. Binary Seed 0~4 실행
5. 해당 데이터셋 Validation 공통 epoch 선정
6. Validation 기반 K 및 alpha 계산
7. 보정값 확인 및 수동 승인
8. Top-k Seed 0~4 실행
9. Dynamic Seed 0~4 실행
10. 결과 검증, 실행시간 집계, 보고 및 백업

## K 및 alpha 선정
- 해당 데이터셋 Validation 5개 Seed 사용
- 0.5%, 1%, 2%, 5% 후보 비율
- 현재 규칙: 마지막 공통 Validation epoch
- 점수 간격 기반 후보 비교 후 5-Seed 중앙값
- Test 라벨을 파라미터 선정에 사용하지 않음
- 사람의 승인 전 Top-k/Dynamic 실행 차단

## 재개 및 오류
- COMPLETED: 결과 재검증 후 SKIP
- RUNNING/INTERRUPTED/JOB_FAILED:
  자동 삭제·재실행 금지, 산출물 및 로그 검토
- SIGTERM·프로세스 정리 통합 검증 필요

## 실행시간
- Seed별 wall-clock 측정
- 전략별 5-Seed 합계
- 데이터셋별 15개 작업 합계
- 단계별 시간은 확인된 측정값만 사용

## 현재 결과
- 검증된 결과 파일: {verified}/15
- 성능 지표: 내부 스키마 검증 대기
- 전체 자동 복구: 검증 대기

## 유의사항
- 확인되지 않은 성능 지표를 생성하지 않는다.
- 실제 실험은 pids-poi.py의 명시적 실행 승인으로만 시작한다.
- 다른 팀원의 실험 산출물과 Bug A/B 코드를 수정하지 않는다.
"""

    (output_root / "TEAM_GUIDE.md").write_text(
        guide, encoding="utf-8"
    )

    print(f"[REPORT] {dataset}: {verified}/15 결과 파일 확인")
    print("[REPORT] 실행시간:", timing["status"])
    print("[REPORT] 성능 지표: 스키마 검증 대기")
    print("[REPORT] 저장:", output_root)

    return result


def backup_report(folder):
    folder = Path(folder)
    archive = folder.parent / (folder.name + ".tar.gz")
    manifest = folder.parent / (folder.name + ".sha256.json")

    if archive.exists() or manifest.exists():
        raise RuntimeError("기존 백업 보존: 덮어쓰기 금지")

    for p in folder.rglob("*"):
        if p.is_symlink():
            raise RuntimeError("심볼릭 링크 백업 거부: " + str(p))

    with tarfile.open(archive, "x:gz") as tar:
        tar.add(folder, arcname=folder.name)

    record = {
        "archive": str(archive),
        "sha256": checksum(archive),
        "bytes": archive.stat().st_size,
        "created_at_utc": now(),
        "scope": "report-and-manifest-only",
        "full_experiment_backup": False,
    }

    write_json(manifest, record)

    if checksum(archive) != record["sha256"]:
        raise RuntimeError("CRITICAL: 백업 SHA-256 불일치")

    print("[BACKUP PASS]", archive)
    print("[SHA256 PASS]", record["sha256"])
    print("[NOTICE] 전체 PKL/PTH 백업은 포함되지 않음")


def selftest():
    from unittest.mock import patch

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        path = root / "test.json"

        write_json(path, {"test": True})
        assert json.loads(path.read_text())["test"]

        try:
            write_json(path, {"test": False})
        except RuntimeError:
            pass
        else:
            raise AssertionError("덮어쓰기 방지 실패")

        assert len(checksum(path)) == 64

        # 백업 검증
        folder = root / "bundle"
        folder.mkdir()
        shutil.copy2(path, folder / "test.json")

        backup_report(folder)
        assert (root / "bundle.tar.gz").is_file()
        assert (root / "bundle.sha256.json").is_file()

        # 실제 PIDSMaker 작업 실행 금지
        assert metrics_status()["precision"] is None
        assert metrics_status()["recall"] is None

        assert audit_state_file(
            root / "missing-state.jsonl"
        )["status"] == "NEW"

    print("[PASS] JSON 생성 및 덮어쓰기 차단")
    print("[PASS] SHA-256")
    print("[PASS] 보고서 백업·무결성")
    print("[PASS] 결과 미확인 시 성능값 생성 차단")
    print("[PASS] 신규 작업 상태 확인")
    print("[PASS] 실제 학습 미실행")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "action", choices=("test", "finalize")
    )
    ap.add_argument(
        "--dataset", choices=NAMES,
        default="CADETS_E3",
    )
    ap.add_argument(
        "--team",
        choices=("member1", "member2", "member3", "member4"),
        default="member1",
    )
    ap.add_argument(
        "--lr", type=float, default=0.001
    )
    ap.add_argument(
        "--hid", type=int, default=320
    )
    ap.add_argument(
        "--emb", type=int, default=256
    )
    ap.add_argument(
        "--window", type=int, default=600
    )
    args = ap.parse_args()

    if args.action == "test":
        selftest()
        return

    params = {
        "lr": args.lr,
        "hid": args.hid,
        "out_dim": args.hid,
        "emb_dim": args.emb,
        "time_window": args.window,
        "dropout": 0.3,
        "epochs": 12,
    }

    name = NAMES[args.dataset]
    stamp = datetime.now(timezone.utc).strftime(
        "%Y%m%dT%H%M%SZ"
    )

    folder = EXPS / name / "reports" / (
        "finalize-" + stamp
    )

    with acquire_poi_locks(args.team, args.dataset):
        result = report(args.dataset, params, folder)
        backup_report(folder)

    print("\n===== 최종 점검 결과 =====")
    print("보고서 생성: PASS")
    print("파일 목록 생성: PASS")
    print("보고서 백업: PASS")
    print("성능 지표:", result["metrics"]["status"])
    print("실험 자동화 전체 완료 여부: 별도 검증 필요")


if __name__ == "__main__":
    main()
