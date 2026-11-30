#!/usr/bin/env python3
"""Read-only resource checks before PIDSMaker execution."""

import shutil
import subprocess
from pathlib import Path

ROOT = Path("/mnt/ssd4t/swupbl")

GIB = 1024 ** 3
MIN_DISK_FREE = 100 * GIB
MIN_RAM_AVAILABLE = 16 * GIB
MIN_GPU_FREE = 16 * 1024  # MiB


class ResourceWait(RuntimeError):
    pass


def get_ram_available():
    with open("/proc/meminfo", encoding="utf-8") as file:
        for line in file:
            if line.startswith("MemAvailable:"):
                return int(line.split()[1]) * 1024
    raise ResourceWait("RESOURCE_WAIT: MemAvailable 확인 실패")


def get_gpu_free_mib():
    try:
        result = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=memory.free",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=15,
            check=True,
        )
        values = [
            int(line.strip())
            for line in result.stdout.splitlines()
            if line.strip()
        ]
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise ResourceWait(
            f"RESOURCE_WAIT: GPU 상태 확인 실패: {exc}"
        ) from exc

    if not values:
        raise ResourceWait("RESOURCE_WAIT: GPU 정보 없음")

    return min(values)


def check_resources():
    disk_free = shutil.disk_usage(ROOT).free
    ram_available = get_ram_available()
    gpu_free = get_gpu_free_mib()

    print(f"SSD 여유: {disk_free / GIB:.2f} GiB")
    print(f"RAM 가용: {ram_available / GIB:.2f} GiB")
    print(f"GPU 최소 여유: {gpu_free} MiB")

    problems = []

    if disk_free < MIN_DISK_FREE:
        problems.append("SSD 여유 공간 100GiB 미만")
    if ram_available < MIN_RAM_AVAILABLE:
        problems.append("RAM 가용 공간 16GiB 미만")
    if gpu_free < MIN_GPU_FREE:
        problems.append("GPU 여유 VRAM 16GiB 미만")

    if problems:
        raise ResourceWait(
            "RESOURCE_WAIT: " + "; ".join(problems)
        )

    print("RESOURCE_OK: 자원 검사 통과")
    return True


if __name__ == "__main__":
    try:
        check_resources()
    except ResourceWait as exc:
        print(exc)
        raise SystemExit(2)
