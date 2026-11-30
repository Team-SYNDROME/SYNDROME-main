"""Validate and collect POI experiment hyperparameters."""

import json
import math

def positive_float(name):
    while True:
        value = input(f"{name}: ").strip()
        try:
            number = float(value)
            if math.isfinite(number) and number > 0:
                return number
        except ValueError:
            pass
        print("오류: 0보다 큰 유한한 숫자를 입력하세요.")


def positive_int(name):
    while True:
        value = input(f"{name}: ").strip()
        try:
            number = int(value)
            if number > 0 and str(number) == value:
                return number
        except ValueError:
            pass
        print("오류: 양의 정수를 입력하세요.")


def collect_params():
    print("\n===== POI 실험 하이퍼파라미터 =====")
    print("해당 데이터셋의 확정된 튜닝 결과를 입력하세요.")

    hid = positive_int("Hidden / Output Dimension")

    params = {
        "lr": positive_float("Learning Rate"),
        "hid": hid,
        "out_dim": hid,
        "emb_dim": positive_int("Embedding Dimension"),
        "time_window": positive_int("Time Window"),
        "dropout": 0.3,
        "epochs": 12,
    }

    print("\n입력 설정:")
    print(json.dumps(params, indent=2, ensure_ascii=False))

    while True:
        answer = input("위 파라미터를 사용하시겠습니까? (Y/N): ").strip().lower()
        if answer == "y":
            return params
        if answer == "n":
            return None
        print("Y 또는 N을 입력하세요.")
