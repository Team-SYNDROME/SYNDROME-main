"""Strict experiment-local dataset path identity."""
from pathlib import Path

DATASETS = {
    "CADETS_E3": "cadets",
    "THEIA_E3": "theia",
    "CLEARSCOPE_E3": "clearscope",
}
EXPERIMENTS = Path("/mnt/ssd4t/swupbl/experiments/poi")

def name_for_root(root):
    root = Path(root).absolute()
    if root.parent != EXPERIMENTS:
        raise ValueError(f"POI 데이터셋 실험 루트가 아닙니다: {root}")
    matches = [
        name for name, short in DATASETS.items()
        if root.name == short
    ]
    if len(matches) != 1:
        raise ValueError(f"지원하지 않는 데이터셋 루트: {root}")
    if root.is_symlink():
        raise ValueError(f"심볼릭 링크 실험 루트 거부: {root}")
    return matches[0]

def root_for_dataset(dataset):
    if dataset not in DATASETS:
        raise ValueError(f"지원하지 않는 데이터셋: {dataset}")
    return EXPERIMENTS / DATASETS[dataset]
