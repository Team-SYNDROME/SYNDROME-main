#!/usr/bin/env python3
import json
import math
from pathlib import Path

DATASETS = (
    "CADETS_E3",
    "THEIA_E3",
    "THEIA_E5",
    "CLEARSCOPE_E3",
    "CLEARSCOPE_E5",
)

CONDITIONS = ("A0B0", "A1B0", "A0B1", "A1B1")
SEEDS = tuple(range(5))


def positive_float(name):
    while True:
        value = input(f"{name}: ").strip()
        try:
            number = float(value)
            if math.isfinite(number) and number > 0:
                return number
        except ValueError:
            pass
        print(f"오류: {name}은 0보다 큰 숫자여야 합니다.")


def positive_int(name):
    while True:
        value = input(f"{name}: ").strip()
        try:
            number = int(value)
            if number > 0 and str(number) == value:
                return number
        except ValueError:
            pass
        print(f"오류: {name}은 양의 정수여야 합니다.")


def collect_config():
    print("=" * 55)
    print("SYN-DROME | PIDSMaker Bug A/B 자동화")
    print("=" * 55)

    print("\n[1] 데이터셋 선택")
    for i, dataset in enumerate(DATASETS, 1):
        print(f"{i}. {dataset}")

    while True:
        choice = input("데이터셋 번호: ").strip()
        if choice.isdigit() and 1 <= int(choice) <= len(DATASETS):
            dataset = DATASETS[int(choice) - 1]
            break
        print("오류: 1~5 중 선택하세요.")

    print("\n[2] 최종 하이퍼파라미터 입력")
    lr = positive_float("Learning Rate (LR)")
    hid = positive_int("Hidden / Output Dimension")
    emb = positive_int("Embedding Dimension")
    tw = positive_int("Time Window")

    config = {
        "dataset": dataset,
        "lr": lr,
        "hid": hid,
        "out_dim": hid,
        "emb_dim": emb,
        "time_window": tw,
        "dropout": 0.3,
        "epochs": 12,
        "conditions": list(CONDITIONS),
        "seeds": list(SEEDS),
        "bug_c_fixed": True,
        "triage_score_method": "degree_recon",
    }

    print("\n[3] 입력 설정 확인")
    print(json.dumps(config, indent=2, ensure_ascii=False))
    print("\n총 실행 예정: 4개 조합 × Seed 5개 = 20회")

    while True:
        answer = input("\n위 설정으로 진행하시겠습니까? (Y/N): ").strip().lower()
        if answer == "y":
            return config
        if answer == "n":
            print("설정 입력을 취소했습니다.")
            return None
        print("Y 또는 N을 입력하세요.")


if __name__ == "__main__":
    config = collect_config()
    if config is not None:
        print("\n입력 검증 완료.")
        print("※ 실제 실험 실행은 아직 연결되지 않았습니다.")
