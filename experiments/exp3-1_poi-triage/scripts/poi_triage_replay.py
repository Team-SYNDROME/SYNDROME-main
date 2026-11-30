#!/usr/bin/env python3
"""Replay POI triage from an existing selected evaluation epoch."""

import argparse
import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path

import torch

ROOT = Path("/mnt/ssd4t/swupbl")
WORK = ROOT / "experiments/poi-epoch-fix-JyIZ0XLb"
DATASETS = {
    "cadets": "CADETS_E3",
    "theia": "THEIA_E3",
    "clearscope": "CLEARSCOPE_E3",
}


def sha256(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def require_file(path):
    path = Path(path)
    if path.is_symlink() or not path.is_file():
        raise RuntimeError(f"파일 검증 실패: {path}")
    if path.stat().st_size == 0:
        raise RuntimeError(f"빈 파일: {path}")
    return path


def native(value):
    if isinstance(value, dict):
        return {str(k): native(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [native(v) for v in value]
    if isinstance(value, (int, float, str, bool)) or value is None:
        return value
    if hasattr(value, "item"):
        return native(value.item())
    return str(value)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--dataset", choices=DATASETS, required=True)
    p.add_argument("--seed", type=int, choices=range(5), required=True)
    p.add_argument("--strategy", choices=("binary", "topk", "dynamic"),
                   required=True)
    p.add_argument("--preflight", action="store_true")
    p.add_argument("--selection-json", type=Path, required=True)
    p.add_argument("--command-json", type=Path, required=True)
    p.add_argument("--output-dir", type=Path, required=True)
    args = p.parse_args()

    dataset = DATASETS[args.dataset]
    source = ROOT / "experiments/poi" / args.dataset / f"seed_{args.seed}"
    code = ROOT / f"pidsmaker-poi-{args.dataset}"

    output = args.output_dir.resolve(strict=False)
    if not output.is_relative_to(WORK.resolve()):
        raise RuntimeError("출력 경로는 격리 작업 디렉터리 내부여야 합니다")
    if output.exists() or output.is_symlink():
        raise RuntimeError("기존 출력 덮어쓰기 금지")

    selection = json.loads(args.selection_json.read_text())
    if selection["dataset"] != dataset or selection["seed"] != args.seed:
        raise RuntimeError("Epoch 선택 기록 불일치")
    if selection["selection_method"] != "MIN_VALIDATION_LOSS":
        raise RuntimeError("Epoch 선정 기준 불일치")
    if selection["test_metrics_used_for_selection"] is not False:
        raise RuntimeError("Test 기반 Epoch 선정 거부")

    epoch = selection["selected_epoch"]
    if type(epoch) is not int or epoch < 0:
        raise RuntimeError("Epoch 값 형식 오류")
    if selection.get("status") != "SELECTED_PENDING_TRIAGE":
        raise RuntimeError("Epoch 선택 상태 불일치")
    stats_file = require_file(selection["stats_path"])
    result_file = require_file(selection["result_path"])
    expected_eval = source / "evaluation"
    if not expected_eval.is_dir() or expected_eval.is_symlink():
        raise RuntimeError("원본 Evaluation 경로 검증 실패")

    for path in (stats_file, result_file):
        if not path.resolve().is_relative_to(expected_eval.resolve()):
            raise RuntimeError("평가 파일 경로 이탈")
    if stats_file.name != f"stats_model_epoch_{epoch}.pth":
        raise RuntimeError("Before Epoch 불일치")
    if result_file.name != f"result_model_epoch_{epoch}.pth":
        raise RuntimeError("Triage 입력 Epoch 불일치")

    command = json.loads(args.command_json.read_text())
    if not isinstance(command, list) or not all(
        isinstance(x, str) for x in command
    ):
        raise RuntimeError("실행 인자 형식 오류")
    if command[:2] != [f"velox_poi_{args.strategy}", dataset]:
        raise RuntimeError("전략 또는 데이터셋 불일치")

    forbidden = {
        "--artifact_dir", "--restart_from_scratch",
        "--force_restart", "--from_weights",
    }
    if any(x.split("=", 1)[0] in forbidden for x in command):
        raise RuntimeError("금지된 실행 인자")

    sys.path.insert(0, str(code))
    os.chdir(code)

    from pidsmaker.config.pipeline import (
        get_runtime_required_args,
        get_yml_cfg,
    )
    from pidsmaker.tasks.triage import (
        get_new_stats,
        transfer_results_of_node_evaluation,
    )
    from pidsmaker.triage.tracing_methods import depimpact

    # PIDSMaker 설정 생성 시 원본 실험 폴더를 절대 사용하지 않음.
    with tempfile.TemporaryDirectory(
        prefix="poi-replay-config-", dir=WORK
    ) as temp:
        temp_root = Path(temp).resolve()
        cli = command + [
            f"--artifact_dir={temp_root}",
            "--database_host=/mnt/ssd4t/swupbl/postgres-socket",
            "--database_port=55432",
            "--database_user=swupbl",
            "--database_password=",
        ]

        parsed, unknown = get_runtime_required_args(
            return_unknown_args=True, args=cli
        )
        if unknown:
            raise RuntimeError(f"알 수 없는 설정 인자: {unknown}")

        cfg = get_yml_cfg(parsed)

        if cfg.triage.used_method != "depimpact":
            raise RuntimeError("depimpact 설정이 아닙니다")
        if cfg.triage.depimpact.poi_mode != args.strategy:
            raise RuntimeError("POI 전략 설정 불일치")

        # Approved validation-only calibration: fixed transfer across epochs.
        calibration_info = None
        if args.strategy in ("topk", "dynamic"):
            calibration_dir = ROOT / "experiments/poi" / args.dataset
            calibration_file = require_file(
                calibration_dir / "calibration_final.json"
            )
            approval_file = require_file(
                calibration_dir / "calibration_approval.json"
            )
            calibration = json.loads(calibration_file.read_text())
            approval = json.loads(approval_file.read_text())

            if approval.get("approved") is not True:
                raise RuntimeError("K·alpha 미승인")
            if calibration.get("dataset") != dataset:
                raise RuntimeError("보정 데이터셋 불일치")
            if approval.get("dataset") != dataset:
                raise RuntimeError("승인 데이터셋 불일치")
            if calibration.get("source_split") != "validation":
                raise RuntimeError("Validation 기반 보정이 아님")
            if approval.get("calibration_sha256") != sha256(calibration_file):
                raise RuntimeError("보정 파일 SHA-256 불일치")
            if type(approval.get("epoch")) is not int:
                raise RuntimeError("보정 Epoch 기록 오류")

            k = calibration.get("k")
            alpha = calibration.get("alpha")
            if type(k) is not int or k < 1:
                raise RuntimeError("K 값 오류")
            if type(alpha) not in (int, float) or not (0 < alpha <= 1):
                raise RuntimeError("alpha 값 오류")
            if approval.get("k") != k or approval.get("alpha") != alpha:
                raise RuntimeError("승인값과 보정값 불일치")

            cfg.triage.depimpact.poi_k = k
            cfg.triage.depimpact.poi_alpha = alpha

            calibration_info = {
                "source_split": "validation",
                "calibration_epoch": approval["epoch"],
                "evaluation_epoch": epoch,
                "application": "FIXED_VALIDATION_CALIBRATION_TRANSFER",
                "k": k,
                "alpha": alpha,
                "calibration_sha256": sha256(calibration_file),
                "approval_source": str(approval_file),
            }
            print("[CALIBRATION VERIFIED]", calibration_info)

        # 동일 설정에서 계산된 정확한 기존 산출물 경로만 채택.
        def existing_task(task):
            tmp_path = Path(getattr(cfg, task)._task_path)
            relative = tmp_path.relative_to(temp_root)
            original = source / relative
            if not original.is_dir() or original.is_symlink():
                raise RuntimeError(f"기존 {task} 경로 없음: {original}")
            return original

        training = existing_task("training")
        evaluation = existing_task("evaluation")
        feat = existing_task("feat_inference")
        transformation = existing_task("transformation")

        if not stats_file.is_relative_to(evaluation):
            raise RuntimeError("Evaluation 설정 해시 불일치")
        if not result_file.is_relative_to(evaluation):
            raise RuntimeError("Evaluation 결과 해시 불일치")

        cfg.training._edge_losses_dir = str(training / "edge_losses")
        cfg.evaluation._precision_recall_dir = str(
            evaluation / "precision_recall_dir"
        )
        cfg.feat_inference._edge_embeds_dir = str(
            feat / "edge_embeds"
        )
        cfg.transformation._graphs_dir = str(
            transformation / "nx"
        )

        test_dir = Path(cfg.feat_inference._edge_embeds_dir) / "test"
        if not test_dir.is_dir():
            raise RuntimeError("기존 Test 임베딩 경로 없음")

        tw_files = sorted(x.name for x in test_dir.iterdir())
        tw_to_time = {
            i: filename[:-20]
            for i, filename in enumerate(tw_files)
        }

        # 실제 Triage 없이 모든 설정과 입력 경로를 검증한다.
        if args.preflight:
            print("[PREFLIGHT PASS]")
            print("Dataset:", dataset)
            print("Seed:", args.seed)
            print("Strategy:", args.strategy)
            print("Selected Epoch:", epoch)
            print("Stats:", stats_file)
            print("Result:", result_file)
            print("Output:", output)
            print("Triage 실행 없음 / 기존 결과 변경 없음")
            return

        # 모든 검증이 끝난 다음에만 새 출력 디렉터리 생성.
        output.mkdir(parents=True, exist_ok=False)
        cfg.triage._tracing_graph_dir = str(output / "tracing_graphs")

        before = torch.load(stats_file, map_location="cpu")
        raw = torch.load(result_file, map_location="cpu")

        method = cfg.evaluation.used_method.strip()
        if method == "node_tw_evaluation":
            results = raw
        elif method == "node_evaluation":
            results = transfer_results_of_node_evaluation(
                raw, tw_to_time, cfg
            )
        else:
            raise RuntimeError(f"지원하지 않는 평가 방식: {method}")

        tw_to_info, _ = depimpact.main(results, tw_to_time, cfg)
        after = get_new_stats(tw_to_info, results, cfg)

        report = {
            "dataset": dataset,
            "seed": args.seed,
            "strategy": args.strategy,
            "triage_selected_epoch": epoch,
            "selection_method": "MIN_VALIDATION_LOSS",
            "validation_loss": selection["selected_validation_loss"],
            "test_metrics_used_for_selection": False,
            "calibration": calibration_info,
            "before": native(before),
            "after": native(after),
            "before_source": str(stats_file),
            "triage_input_source": str(result_file),
            "before_sha256": sha256(stats_file),
            "triage_input_sha256": sha256(result_file),
            "triage_output": str(output / "tracing_graphs/results.pth"),
        }

        with (output / "epoch_verified_metrics.json").open(
            "x", encoding="utf-8"
        ) as f:
            json.dump(report, f, ensure_ascii=False, indent=2)

        print("[PASS] Triage 전용 실행 및 Epoch 검증 완료")
        print("Epoch:", epoch)
        print("결과:", output)


if __name__ == "__main__":
    main()
