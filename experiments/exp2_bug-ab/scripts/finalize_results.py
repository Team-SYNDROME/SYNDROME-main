#!/usr/bin/env python3
"""Validate and aggregate all 20 Bug A/B seed results."""

import csv
import math
from pathlib import Path

from artifact_paths import artifact_path
from bug_effects import calculate_effects
from effects_csv import save_effects_csv
from input_config import CONDITIONS, SEEDS
from metrics_csv import FIELDS
from metrics_summary import summarize_five_seeds, save_summary
from resume_guard import decide_resume
from run_state import latest_states


def finalize_results(team, jobs, revision):
    expected = {
        (condition, seed)
        for condition in CONDITIONS
        for seed in SEEDS
    }

    actual = [(j["condition"], j["seed"]) for j in jobs]

    if len(actual) != 20 or set(actual) != expected:
        raise RuntimeError("CRITICAL: 20개 작업 구성 불일치")

    paths = [artifact_path(team, j, revision) for j in jobs]
    run_root = paths[0].parent.parent
    state_file = run_root / "run_state.jsonl"
    states = latest_states(state_file)

    condition_csvs = {condition: [] for condition in CONDITIONS}
    condition_rows = {condition: {} for condition in CONDITIONS}

    for job, original in zip(jobs, paths):
        condition = job["condition"]
        seed = job["seed"]
        key = (job["dataset"], condition, seed)
        record = states.get(key)

        if record is None or record["state"] != "COMPLETED":
            raise RuntimeError(
                f"CRITICAL: 미완료 작업: {key}"
            )

        detail = record.get("detail")
        if not isinstance(detail, dict):
            raise RuntimeError("CRITICAL: 완료 상태 상세정보 오류")

        saved_path = detail.get("artifact")
        if not isinstance(saved_path, str) or not saved_path:
            raise RuntimeError("CRITICAL: 완료 산출물 경로 누락")

        artifact = Path(saved_path)

        allowed = (
            artifact == original
            or (
                artifact.parent == original.parent
                and artifact.name.startswith(original.name + ".attempt")
                and artifact.name[len(original.name + ".attempt"):].isdigit()
            )
        )
        if not allowed:
            raise RuntimeError("CRITICAL: 완료 경로 불일치")

        experiment_name = f"bug_ab_{condition}_seed{seed}"

        if decide_resume(
            state_file, job, artifact, experiment_name
        ) != "SKIP_COMPLETED":
            raise RuntimeError("CRITICAL: 완료 검증 실패")

        csv_path = artifact / "seed_metrics.csv"

        with csv_path.open(newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            if reader.fieldnames != list(FIELDS):
                raise RuntimeError("CRITICAL: CSV 헤더 불일치")
            rows = list(reader)

        if len(rows) != 1:
            raise RuntimeError("CRITICAL: Seed CSV 행 수 오류")

        row = rows[0]

        if (
            row["dataset"] != job["dataset"]
            or row["condition"] != condition
            or int(row["seed"]) != seed
            or row["revision"] != revision
        ):
            raise RuntimeError("CRITICAL: Seed CSV 메타데이터 불일치")

        for field in FIELDS[7:]:
            try:
                value = float(row[field])
            except (TypeError, ValueError) as exc:
                raise RuntimeError(
                    f"CRITICAL: 지표 변환 실패: {field}"
                ) from exc
            if not math.isfinite(value):
                raise RuntimeError(
                    f"CRITICAL: 비정상 지표: {field}"
                )

        condition_csvs[condition].append(csv_path)
        condition_rows[condition][seed] = row

    all_summary = []
    for condition in CONDITIONS:
        all_summary.extend(
            summarize_five_seeds(condition_csvs[condition])
        )

    effects = calculate_effects(condition_rows)

    summary_path = run_root / "metrics_summary.csv"
    effects_path = run_root / "bug_effects.csv"

    outputs = (summary_path, effects_path)

    if any(p.exists() or p.is_symlink() for p in outputs):
        if not all(p.is_file() and not p.is_symlink() for p in outputs):
            raise RuntimeError(
                "CRITICAL: 기존 분석 파일 일부 누락 또는 형식 오류"
            )

        import io
        import json
        from effects_csv import FIELDS as EFFECT_FIELDS

        summary_fields = (
            "dataset", "condition", "revision", "metric",
            "n", "mean", "std", "min", "max", "rsd_percent",
        )

        expected_summary = io.StringIO()
        writer = csv.DictWriter(
            expected_summary, fieldnames=summary_fields
        )
        writer.writeheader()
        writer.writerows(all_summary)

        expected_effects = io.StringIO()
        writer = csv.DictWriter(
            expected_effects, fieldnames=EFFECT_FIELDS
        )
        writer.writeheader()
        for effect in effects:
            row = dict(effect)
            row["paired_deltas"] = json.dumps(
                effect["paired_deltas"]
            )
            writer.writerow(row)

        for output, expected_text in (
            (summary_path, expected_summary.getvalue()),
            (effects_path, expected_effects.getvalue()),
        ):
            with output.open(
                newline="", encoding="utf-8"
            ) as file:
                existing = list(csv.DictReader(file))

            expected = list(
                csv.DictReader(io.StringIO(expected_text))
            )

            if existing != expected:
                raise RuntimeError(
                    "CRITICAL: 기존 분석값과 재계산 결과 불일치: "
                    f"{output}"
                )

        print(
            "기존 분석 CSV 검증 완료: 변경 없이 재사용",
            flush=True,
        )
    else:
        save_summary(summary_path, all_summary)
        save_effects_csv(effects_path, effects)

    return {
        "verified_seeds": 20,
        "summary_path": str(summary_path),
        "effects_path": str(effects_path),
        "summary_rows": len(all_summary),
        "effect_rows": len(effects),
    }


if __name__ == "__main__":
    print("FINALIZE RESULTS MODULE READY")
    print("실제 결과 집계는 실행하지 않았습니다.")
