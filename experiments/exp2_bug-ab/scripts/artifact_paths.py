#!/usr/bin/env python3
"""Isolated artifact paths for Bug A/B experiments."""

import hashlib
import json
from pathlib import Path

from input_config import DATASETS, CONDITIONS, SEEDS
from run_lock import TEAMS

ROOT = Path("/mnt/ssd4t/swupbl/experiments/bug-ab")


def config_signature(config, revision):
    if not isinstance(revision, str) or len(revision) != 40:
        raise ValueError("Invalid Git revision")

    settings = {
        "dataset": config["dataset"],
        "lr": config["lr"],
        "hid": config["hid"],
        "out_dim": config["out_dim"],
        "emb_dim": config["emb_dim"],
        "time_window": config["time_window"],
        "dropout": config["dropout"],
        "epochs": config["epochs"],
        "revision": revision,
    }

    payload = json.dumps(settings, sort_keys=True)
    return hashlib.sha256(payload.encode()).hexdigest()[:16]


def artifact_path(team, job, revision):
    if team not in TEAMS:
        raise ValueError("Invalid team")
    if job["dataset"] not in DATASETS:
        raise ValueError("Invalid dataset")
    if job["condition"] not in CONDITIONS:
        raise ValueError("Invalid condition")
    if type(job["seed"]) is not int or job["seed"] not in SEEDS:
        raise ValueError("Invalid seed")

    signature = config_signature(job, revision)

    return (
        ROOT
        / team
        / job["dataset"]
        / signature
        / job["condition"]
        / f"seed{job['seed']}"
    )
