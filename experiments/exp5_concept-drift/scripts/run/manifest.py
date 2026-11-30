#!/usr/bin/env python3
"""Concept Drift 날짜 manifest 생성기 (표준 라이브러리 전용).

PIDSMaker config.py의 DATASET_DEFAULT_CONFIG를 import 없이 AST로 읽어
날짜별 dataset/date/original_split/role/status JSON을 만든다.
실제 그래프나 DB 존재 여부는 확인하지 않으므로 status는 항상 planned다.

역할 규칙 (가이드 1.3.4)
  E3: train -> train_reference, val -> validation_reference,
      test/unused -> evaluation
  E5: 모든 날짜 -> evaluation (E5는 학습·임계값 산출에 쓰지 않음)
"""
import argparse
import ast
import json
import re
import sys
from datetime import datetime
from pathlib import Path

DEFAULT_CONFIG = "/mnt/ssd4t/swupbl/pidsmaker/pidsmaker/config/config.py"
SPLIT_KEYS = {
    "train": "train_dates",
    "val": "val_dates",
    "test": "test_dates",
    "unused": "unused_dates",
}
E3_ROLES = {
    "train": "train_reference",
    "val": "validation_reference",
    "test": "evaluation",
    "unused": "evaluation",
}
DATASET_RE = re.compile(r"^[A-Z0-9]+_E[35]$")


class ManifestError(Exception):
    """manifest를 신뢰할 수 없을 때 발생한다."""


def load_dataset_config(config_path, dataset):
    """config.py를 실행하지 않고 지정 데이터셋의 설정만 읽는다."""
    source = Path(config_path).read_text(encoding="utf-8")
    for node in ast.parse(source).body:
        if not isinstance(node, ast.Assign):
            continue
        if not any(getattr(t, "id", None) == "DATASET_DEFAULT_CONFIG" for t in node.targets):
            continue
        if not isinstance(node.value, ast.Dict):
            raise ManifestError("DATASET_DEFAULT_CONFIG is not a dict literal")
        names = []
        for key, value in zip(node.value.keys, node.value.values):
            name = ast.literal_eval(key)
            names.append(name)
            if name == dataset:
                return ast.literal_eval(value)
        raise ManifestError(f"unknown dataset {dataset}; available: {sorted(names)}")
    raise ManifestError(f"DATASET_DEFAULT_CONFIG not found in {config_path}")


def role_for(dataset, split):
    if not DATASET_RE.match(dataset):
        raise ManifestError(f"{dataset} is not an E3/E5 dataset name")
    return E3_ROLES[split] if dataset.endswith("_E3") else "evaluation"


def build_manifest(dataset, cfg):
    date_to_split = {}
    for split, key in SPLIT_KEYS.items():
        if key not in cfg:
            raise ManifestError(f"{dataset}: missing {key}")
        for date in cfg[key]:
            try:
                parsed = datetime.strptime(date, "%Y-%m-%d").strftime("%Y-%m-%d")
            except (TypeError, ValueError):
                raise ManifestError(f"{dataset}: invalid date {date!r} in {key}") from None
            if parsed != date:
                raise ManifestError(f"{dataset}: invalid date {date!r} in {key}")
            if date in date_to_split:
                raise ManifestError(
                    f"{dataset}: duplicate date {date} in {date_to_split[date]} and {split}"
                )
            date_to_split[date] = split
    if not date_to_split:
        raise ManifestError(f"{dataset}: no dates")
    return [
        {
            "dataset": dataset,
            "date": date,
            "original_split": date_to_split[date],
            "role": role_for(dataset, date_to_split[date]),
            "status": "planned",
        }
        for date in sorted(date_to_split)
    ]


def validate_manifest(entries, dataset, cfg):
    """저장된 manifest가 config와 일치하는지 검사한다. status 값은 비교하지 않는다."""
    expected = build_manifest(dataset, cfg)
    allowed_status = {"planned", "verified", "missing", "failed"}
    fields = {"dataset", "date", "original_split", "role", "status"}
    if len(entries) != len(expected):
        raise ManifestError(f"{dataset}: {len(entries)} entries, expected {len(expected)}")
    for got, want in zip(entries, expected):
        if set(got) != fields:
            raise ManifestError(f"{dataset}: bad fields {sorted(got)}")
        if got["status"] not in allowed_status:
            raise ManifestError(f"{dataset}: bad status {got['status']!r}")
        for key in fields - {"status"}:
            if got[key] != want[key]:
                raise ManifestError(
                    f"{dataset} {want['date']}: {key}={got[key]!r}, expected {want[key]!r}"
                )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dataset", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--config", default=DEFAULT_CONFIG, help="PIDSMaker config.py path")
    args = parser.parse_args(argv)
    try:
        cfg = load_dataset_config(args.config, args.dataset)
        entries = build_manifest(args.dataset, cfg)
        validate_manifest(entries, args.dataset, cfg)
        output = Path(args.output)
        output.parent.mkdir(parents=True, exist_ok=True)
        with output.open("x", encoding="utf-8") as f:  # 기존 파일 덮어쓰기 금지
            json.dump(entries, f, ensure_ascii=False, indent=2)
            f.write("\n")
    except FileExistsError:
        print(f"ERROR: {args.output} already exists", file=sys.stderr)
        return 1
    except (ManifestError, OSError, SyntaxError, ValueError) as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    counts = {}
    for entry in entries:
        counts[entry["original_split"]] = counts.get(entry["original_split"], 0) + 1
    print(f"OK {args.dataset}: {len(entries)} dates {counts} -> {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
