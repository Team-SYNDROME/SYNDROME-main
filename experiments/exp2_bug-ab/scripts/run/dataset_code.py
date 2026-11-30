"""Select the pinned PIDSMaker worktree for each E3 dataset."""

from pathlib import Path

ROOT = Path("/mnt/ssd4t/swupbl")

DATASET_WORKTREES = {
    "CADETS_E3": "pidsmaker-bug-ab-cadets",
    "THEIA_E3": "pidsmaker-bug-ab-theia",
    "CLEARSCOPE_E3": "pidsmaker-bug-ab-clearscope",
}

def code_dir(dataset):
    try:
        name = DATASET_WORKTREES[dataset]
    except KeyError:
        raise ValueError(f"Unsupported Bug A/B dataset: {dataset}")
    return ROOT / name
