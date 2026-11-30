"""Build POI experiment commands without executing them."""

from pathlib import Path

ROOT = Path("/mnt/ssd4t/swupbl")
SHA = "438a05a7c55256f639e5b5945cf4828fe3ee078e"

DATASETS = {
    "CADETS_E3": "cadets",
    "THEIA_E3": "theia",
    "CLEARSCOPE_E3": "clearscope",
}

STRATEGIES = ("binary", "topk", "dynamic")


def build_command(job, params):
    dataset = job["dataset"]
    seed = job["seed"]
    strategy = job["strategy"]

    if dataset not in DATASETS:
        raise ValueError("Invalid dataset")

    if type(seed) is not int or seed not in range(5):
        raise ValueError("Invalid seed")

    if strategy not in STRATEGIES:
        raise ValueError("Invalid POI strategy")

    code_dir = ROOT / f"pidsmaker-poi-{DATASETS[dataset]}"
    config = f"velox_poi_{strategy}"

    if not (code_dir / "config" / f"{config}.yml").is_file():
        raise FileNotFoundError(f"Missing config: {config}")

    required = (
        "lr", "hid", "out_dim", "emb_dim",
        "dropout", "epochs", "time_window",
    )

    for key in required:
        if key not in params:
            raise ValueError(f"Missing parameter: {key}")

    args = [
        config,
        dataset,
        f"--training.lr={params['lr']}",
        f"--training.node_hid_dim={params['hid']}",
        f"--training.node_out_dim={params['out_dim']}",
        f"--featurization.emb_dim={params['emb_dim']}",
        f"--training.encoder.dropout={params['dropout']}",
        f"--training.num_epochs={params['epochs']}",
        f"--construction.time_window_size={params['time_window']}",
        f"--featurization.seed={seed}",
        f"--training.seed={seed}",
    ]

    return code_dir, args
