"""POI execution time and resource checks."""

import shutil
import subprocess
from datetime import datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path("/mnt/ssd4t/swupbl")
KST = ZoneInfo("Asia/Seoul")
GIB = 1024 ** 3

MIN_DISK = 100 * GIB
MIN_RAM = 16 * GIB
MIN_GPU_MIB = 16 * 1024


class ResourceWait(RuntimeError):
    pass


def check_time():
    now = datetime.now(KST)
    current = now.time()

    allowed = (
        current >= time(22, 0)
        or current < time(10, 0)
    )

    if not allowed:
        raise ResourceWait(
            f"RESOURCE_WAIT: 서버 할당시간 외 ({now:%H:%M} KST)"
        )

    print(f"TIME_OK: {now:%Y-%m-%d %H:%M} KST")
    return True


def check_resources():
    disk = shutil.disk_usage(ROOT).free

    with open("/proc/meminfo", encoding="utf-8") as file:
        available = next(
            (
                int(line.split()[1]) * 1024
                for line in file
                if line.startswith("MemAvailable:")
            ),
            None,
        )

    if available is None:
        raise ResourceWait("RESOURCE_WAIT: RAM 확인 실패")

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
        gpu_values = [
            int(value.strip())
            for value in result.stdout.splitlines()
            if value.strip()
        ]
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise ResourceWait(
            f"RESOURCE_WAIT: GPU 확인 실패: {exc}"
        ) from exc

    if not gpu_values:
        raise ResourceWait("RESOURCE_WAIT: GPU 정보 없음")

    gpu = min(gpu_values)

    print(f"SSD 여유: {disk / GIB:.1f} GiB")
    print(f"RAM 여유: {available / GIB:.1f} GiB")
    print(f"GPU 여유: {gpu} MiB")

    problems = []

    if disk < MIN_DISK:
        problems.append("SSD 100 GiB 미만")
    if available < MIN_RAM:
        problems.append("RAM 16 GiB 미만")
    if gpu < MIN_GPU_MIB:
        problems.append("GPU 16 GiB 미만")

    if problems:
        raise ResourceWait(
            "RESOURCE_WAIT: " + ", ".join(problems)
        )

    print("RESOURCE_OK")
    return True


def preflight():
    check_resources()
    return True


if __name__ == "__main__":
    try:
        preflight()
    except ResourceWait as exc:
        print(exc)
        raise SystemExit(2)
