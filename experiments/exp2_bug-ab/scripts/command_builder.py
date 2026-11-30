#!/usr/bin/env python3
"""PIDSMaker Bug A/B command construction. No execution."""

from pathlib import Path

from dataset_code import code_dir

ROOT = Path("/mnt/ssd4t/swupbl")


CONDITIONS = ("A0B0", "A1B0", "A0B1", "A1B1")


def build_command(job):
    condition = job["condition"]

    if condition not in CONDITIONS:
        raise ValueError(f"Invalid Bug A/B condition: {condition}")

    config_name = f"velox_triage_{condition}_degree_recon"
    config_file = code_dir(job["dataset"]) / "config" / f"{config_name}.yml"

    if not config_file.is_file():
        raise FileNotFoundError(f"Missing config: {config_file}")

    seed = int(job["seed"])
    if seed not in range(5):
        raise ValueError(f"Invalid seed: {seed}")

    args = [
        config_name,
        job["dataset"],
        f"--training.lr={job['lr']}",
        f"--training.node_hid_dim={job['hid']}",
        f"--training.node_out_dim={job['out_dim']}",
        f"--featurization.emb_dim={job['emb_dim']}",
        f"--training.encoder.dropout={job['dropout']}",
        f"--training.num_epochs={job['epochs']}",
        f"--construction.time_window_size={job['time_window']}",
        f"--featurization.seed={seed}",
        f"--training.seed={seed}",
        "--force_restart=featurization",
    ]

    return args
