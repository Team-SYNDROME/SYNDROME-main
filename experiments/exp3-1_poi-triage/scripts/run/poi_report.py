"""Generate a verified POI dataset summary."""

import argparse
import json
from pathlib import Path

STRATEGIES = ("binary", "topk", "dynamic")


def load_json(path):
    path = Path(path)
    if not path.is_file() or path.is_symlink():
        raise FileNotFoundError(path)
    return json.loads(path.read_text(encoding="utf-8"))


def build_report(dataset, calibration_path, timing_path):
    calibration = load_json(calibration_path)
    timing = load_json(timing_path)

    if calibration.get("dataset") != "CADETS_E3":
        raise ValueError("CADETS_E3 보정 결과가 아닙니다.")

    if calibration.get("status") != "CALIBRATED_PENDING_REVIEW":
        raise ValueError("보정 결과 상태가 올바르지 않습니다.")

    if set(calibration.get("seeds", {})) != {
        str(i) for i in range(5)
    }:
        raise ValueError("보정 Seed 누락")

    if timing.get("dataset") != dataset:
        raise ValueError("실행시간 데이터셋 불일치")

    strategies = timing.get("strategies", {})
    if set(strategies) != set(STRATEGIES):
        raise ValueError("전략별 실행시간 누락")

    report = {
        "dataset": dataset,
        "report_status": "PARTIAL_PENDING_METRICS",
        "calibration_source": "CADETS_E3 Validation",
        "validation_seed_count": 5,
        "candidate_ratios": calibration["candidate_ratios"],
        "selection_method": calibration["method"],
        "candidate_summary": calibration["candidate_summary"],
        "selected_ratio": calibration["selected_ratio"],
        "selected_k": calibration["k"],
        "selected_alpha": calibration["alpha"],
        "calibration_status": calibration["status"],
        "selection_reason": (
            "5개 Seed의 후보별 중앙 점수 경계 차이를 "
            "비교하고, 최대값을 갖는 비율을 선택. "
            "동률이면 더 작은 비율 선택."
        ),
        "timing": timing,
        "performance_metrics": "NOT_YET_INTEGRATED",
    }
    return report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dataset", required=True)
    parser.add_argument("--calibration", required=True)
    parser.add_argument("--timing", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()

    if args.dataset not in (
        "CADETS_E3", "THEIA_E3", "CLEARSCOPE_E3"
    ):
        parser.error("지원하지 않는 데이터셋")

    report = build_report(
        args.dataset, args.calibration, args.timing
    )

    output = Path(args.output)
    if not output.parent.is_dir():
        raise FileNotFoundError(output.parent)

    with output.open("x", encoding="utf-8") as file:
        json.dump(report, file, ensure_ascii=False, indent=2)
        file.write("\n")

    print("POI 부분 요약 보고서 생성:", output)


if __name__ == "__main__":
    main()
