"""Resolve exact PIDSMaker task paths without running experiments."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

from poi_command import DATASETS

TASKS = (
    "construction", "transformation", "featurization",
    "feat_inference", "batching", "training",
    "evaluation", "triage",
)

INSPECTOR = r'''
import json
from pidsmaker.config.pipeline import (
    get_runtime_required_args,
    get_yml_cfg,
)

args, unknown = get_runtime_required_args(
    return_unknown_args=True
)
if unknown:
    raise RuntimeError(f"Unknown arguments: {unknown}")

cfg = get_yml_cfg(args)

tasks = (
    "construction", "transformation", "featurization",
    "feat_inference", "batching", "training",
    "evaluation", "triage",
)
print("POI_PATHS_JSON=" + json.dumps({
    name: getattr(cfg, name)._task_path
    for name in tasks
}))
'''


def expected_paths(job):
    dataset = job["dataset"]
    strategy = job["strategy"]
    seed = job["seed"]

    if dataset not in DATASETS:
        raise ValueError("Invalid dataset")
    if strategy not in ("binary", "topk", "dynamic"):
        raise ValueError("Invalid strategy")
    if type(seed) is not int or seed not in range(5):
        raise ValueError("Invalid seed")

    code_dir = Path(job["code_dir"]).resolve()
    artifact = Path(job["artifact_dir"]).absolute()
    command = job["command"]

    expected_code = (
        Path("/mnt/ssd4t/swupbl")
        / f"pidsmaker-poi-{DATASETS[dataset]}"
    ).resolve()

    if code_dir != expected_code:
        raise RuntimeError("CRITICAL: 코드 경로 불일치")

    if not isinstance(command, list) or len(command) < 2:
        raise RuntimeError("CRITICAL: 명령 형식 오류")

    if command[:2] != [
        f"velox_poi_{strategy}", dataset
    ]:
        raise RuntimeError("CRITICAL: 모델·데이터셋 불일치")

    forbidden = (
        "--artifact_dir", "--force_restart",
        "--restart_from_scratch", "--from_weights",
    )

    if any(
        arg.split("=", 1)[0] in forbidden
        for arg in command
    ):
        raise RuntimeError("CRITICAL: 금지된 실행 옵션")

    with tempfile.TemporaryDirectory(
        prefix="poi-exact-path-"
    ) as tmp:
        temp_root = Path(tmp).resolve()

        args = [
            sys.executable, "-c", INSPECTOR,
            *command,
            "--featurization.training_split=train",
            "--database_host=/mnt/ssd4t/swupbl/postgres-socket",
            "--database_port=55432",
            "--database_user=swupbl",
            "--database_password=",
            f"--artifact_dir={temp_root}",
            "--wandb",
            "--project=syndrome-tuning",
            f"--exp=poi_{dataset.lower()}_seed{seed}_{strategy}",
        ]

        proc = subprocess.run(
            args,
            cwd=code_dir,
            text=True,
            capture_output=True,
            timeout=120,
        )

        if proc.returncode != 0:
            raise RuntimeError(
                "CRITICAL: PIDSMaker 경로 계산 실패\n"
                + proc.stderr[-2500:]
            )

        lines = [
            line.removeprefix("POI_PATHS_JSON=")
            for line in proc.stdout.splitlines()
            if line.startswith("POI_PATHS_JSON=")
        ]

        if len(lines) != 1:
            raise RuntimeError(
                "CRITICAL: 경로 계산 출력 이상"
            )

        paths = json.loads(lines[0])

        if set(paths) != set(TASKS):
            raise RuntimeError(
                "CRITICAL: 작업 목록 불일치"
            )

        result = {}

        for task in TASKS:
            temp_path = Path(paths[task])

            try:
                relative = temp_path.relative_to(temp_root)
            except ValueError as exc:
                raise RuntimeError(
                    "CRITICAL: 임시 경로 이탈"
                ) from exc

            result[task] = artifact / relative

        return result
