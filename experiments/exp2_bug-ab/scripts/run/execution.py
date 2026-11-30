#!/usr/bin/env python3
"""Build PIDSMaker execution scripts without running them."""

import shlex
from pathlib import Path

from command_builder import build_command
from dataset_code import code_dir
from run_lock import TEAMS

ROOT = Path("/mnt/ssd4t/swupbl")
SCRIPTS = ROOT / "scripts"



def build_execution_script(team, job, artifact, experiment_name):
    if team not in TEAMS:
        raise ValueError("Invalid team")

    artifact = Path(artifact)

    if not artifact.is_absolute():
        raise ValueError("Artifact path must be absolute")

    if not experiment_name.startswith("bug_ab_"):
        raise ValueError("Invalid experiment name")

    args = build_command(job)
    command = " ".join(shlex.quote(str(arg)) for arg in args)

    script = f"""#!/usr/bin/env bash
set -euo pipefail

source {shlex.quote(str(ROOT / "miniforge3/etc/profile.d/conda.sh"))}
conda activate pids

source {shlex.quote(str(SCRIPTS / f"env-{team}.sh"))}
source {shlex.quote(str(SCRIPTS / "pids-common.sh"))}

cd {shlex.quote(str(code_dir(job["dataset"])))}

export PIDS_ARTIFACT_DIR={shlex.quote(str(artifact))}
export EXP={shlex.quote(experiment_name)}
export WANDB_CONSOLE=wrap

pids {command}
"""
    return script
