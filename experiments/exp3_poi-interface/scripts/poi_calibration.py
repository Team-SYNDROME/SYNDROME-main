
import argparse
import json
import math
from pathlib import Path
from statistics import median

import numpy as np
import pandas as pd

# Validation에서 비교할 POI 후보 비율
RATIOS = (0.005, 0.01, 0.02, 0.05)


def load_validation(val_dir):
    files = sorted(Path(val_dir).glob("*.csv"))

    if not files:
        raise ValueError("Validation CSV files not found")

    # VELOX와 동일하게 노드별 최대 손실값을 점수로 사용
    # 출발 노드와 도착 노드 모두 포함
    global_scores = {}

    for file in files:
        df = pd.read_csv(
            file,
            usecols=["loss", "srcnode", "dstnode"]
        )

        if df.empty:
            continue

        if not np.isfinite(df["loss"].to_numpy()).all():
            raise ValueError(f"Non-finite loss: {file}")

        nodes = pd.concat([
            df[["srcnode", "loss"]].rename(
                columns={"srcnode": "node"}
            ),
            df[["dstnode", "loss"]].rename(
                columns={"dstnode": "node"}
            )
        ])

        maxima = nodes.groupby("node")["loss"].max()

        for node, score in maxima.items():
            node = int(node)
            score = float(score)

            global_scores[node] = max(
                global_scores.get(node, -math.inf),
                score
            )

    return files, global_scores


def analyze(val_dir):
    files, global_scores = load_validation(val_dir)

    per_ratio = {ratio: [] for ratio in RATIOS}
    nonempty_windows = 0

    # 윈도우별 등장 노드에 VELOX 전역 점수 적용
    for file in files:
        df = pd.read_csv(
            file,
            usecols=["srcnode", "dstnode"]
        )

        if df.empty:
            continue

        nodes = pd.unique(
            pd.concat([df["srcnode"], df["dstnode"]])
        )

        scores = np.array(
            [global_scores[int(node)] for node in nodes],
            dtype=float
        )

        scores = np.sort(scores)[::-1]
        n = len(scores)

        if n == 0:
            continue

        nonempty_windows += 1

        maximum = float(scores[0])
        minimum = float(scores[-1])
        spread = maximum - minimum

        for ratio in RATIOS:
            k = max(1, math.ceil(n * ratio))
            kth = float(scores[k - 1])

            next_score = (
                float(scores[k])
                if k < n else kth
            )

            # 후보 경계에서의 정규화된 점수 차이
            gap = (
                max(0.0, kth - next_score) / spread
                if spread > 0 else 0.0
            )

            # Dynamic 임계값 비율
            alpha = (
                kth / maximum
                if maximum > 0 else None
            )

            if alpha is not None and not (0 < alpha <= 1):
                alpha = None

            per_ratio[ratio].append({
                "n": n,
                "k": k,
                "gap": gap,
                "alpha": alpha
            })

    if not nonempty_windows:
        raise ValueError("No nonempty validation windows")

    summary = []

    for ratio, records in per_ratio.items():
        alphas = [
            item["alpha"]
            for item in records
            if item["alpha"] is not None
        ]

        summary.append({
            "ratio": ratio,
            "ratio_percent": ratio * 100,
            "median_k": int(median(
                [item["k"] for item in records]
            )),
            "median_gap": float(median(
                [item["gap"] for item in records]
            )),
            "median_alpha": (
                float(median(alphas))
                if alphas else None
            ),
            "valid_alpha_windows": len(alphas)
        })

    eligible = [
        row for row in summary
        if row["median_alpha"] is not None
    ]

    if not eligible:
        raise ValueError(
            "Cannot derive alpha from validation scores"
        )

    # 잠정 선정 규칙:
    # 후보 경계의 점수 차이가 가장 큰 비율 선택
    # 동률이면 더 작은 POI 비율 선택
    selected = sorted(
        eligible,
        key=lambda row: (
            -row["median_gap"],
            row["ratio"]
        )
    )[0]

    if selected["median_k"] < 1:
        raise ValueError("Invalid calibrated K")

    return {
        "status": "PROVISIONAL",
        "method": "validation_score_gap",
        "windows": len(files),
        "nonempty_windows": nonempty_windows,
        "candidate_summary": summary,
        "selected_ratio": selected["ratio"],
        "k": selected["median_k"],
        "alpha": selected["median_alpha"]
    }


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--val-dir",
        required=True
    )

    parser.add_argument("--output")

    args = parser.parse_args()

    result = analyze(args.val_dir)

    print("\n===== Validation 후보 비교 =====")
    print("비율     K(중앙값)   점수차이     alpha")

    for row in result["candidate_summary"]:
        alpha = row["median_alpha"]

        alpha_str = (
            f"{alpha:.6f}"
            if alpha is not None
            else "N/A"
        )

        print(
            f"{row['ratio_percent']:>4.1f}%"
            f"     {row['median_k']:>6}"
            f"     {row['median_gap']:.6f}"
            f"     {alpha_str}"
        )

    print("\n===== 잠정 선정 결과 =====")
    print("선정 비율:", result["selected_ratio"] * 100, "%")
    print("K:", result["k"])
    print("alpha:", result["alpha"])
    print("상태:", result["status"])

    if args.output:
        output = Path(args.output)

        output.parent.mkdir(
            parents=True,
            exist_ok=True
        )

        output.write_text(
            json.dumps(
                result,
                indent=2,
                ensure_ascii=False
            ) + "\n",
            encoding="utf-8"
        )

        print("결과 저장:", output)


if __name__ == "__main__":
    main()
