"""Validate POI execution prerequisites."""

from poi_calibration_guard import check_calibration

DATASETS = (
    "CADETS_E3",
    "THEIA_E3",
    "CLEARSCOPE_E3",
)
STRATEGIES = ("binary", "topk", "dynamic")


def check_execution_gate(job):
    dataset = job["dataset"]
    strategy = job["strategy"]
    seed = job["seed"]

    if dataset not in DATASETS:
        raise ValueError("Invalid dataset")

    if strategy not in STRATEGIES:
        raise ValueError("Invalid strategy")

    if type(seed) is not int or seed not in range(5):
        raise ValueError("Invalid seed")

    # CADETS Binary는 Validation 보정값 생성에 필요하다.
    if strategy == "binary":
        return {
            "allowed": True,
            "calibration_required": False,
        }

    # 다른 모든 작업은 승인된 공통 K·alpha가 필수다.
    calibration = check_calibration(dataset)

    return {
        "allowed": True,
        "calibration_required": True,
        "k": calibration["k"],
        "alpha": calibration["alpha"],
    }
