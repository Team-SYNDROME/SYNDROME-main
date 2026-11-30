"""Deterministic epoch selection without Test metrics."""

import json
from pathlib import Path

from poi_epoch_review import build_epoch_review
from poi_dataset_scope import name_for_root


def select_epoch(root):
    dataset = name_for_root(root)
    review = build_epoch_review(root)

    common = review["common_epochs"]
    if not common:
        raise RuntimeError("공통 Validation epoch 없음")

    selected = max(common)

    return {
        "dataset": dataset,
        "selected_epoch": selected,
        "candidate_epochs": common,
        "selection_method": "LAST_COMMON_VALIDATION_EPOCH",
        "selection_reason": (
            "5개 Seed 모두에서 존재하는 가장 마지막 "
            "Validation epoch를 동일하게 사용"
        ),
        "test_metrics_used_for_selection": False,
        "status": "EPOCH_SELECTED_PENDING_APPROVAL",
    }


def save_selection(root):
    root = Path(root)
    result = select_epoch(root)

    output = root / "epoch_selection.json"

    if output.exists() or output.is_symlink():
        raise RuntimeError(
            "기존 epoch 선정 결과 덮어쓰기 금지"
        )

    with output.open("x", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
        f.write("\n")

    print("선정 epoch:", result["selected_epoch"])
    print("선정 기준:", result["selection_method"])
    print("상태:", result["status"])

    return result
