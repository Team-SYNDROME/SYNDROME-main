#!/usr/bin/env python3
"""Sample aggregate RSS of processes in a Linux process group."""

import os
import threading


def group_rss_bytes(pgid):
    total = 0

    for entry in os.scandir("/proc"):
        if not entry.name.isdigit():
            continue

        try:
            stat = open(
                f"/proc/{entry.name}/stat",
                encoding="utf-8",
            ).read()

            # Fields after the executable name begin at state (field 3).
            fields = stat.rsplit(")", 1)[1].split()
            process_group = int(fields[2])

            if process_group != pgid:
                continue

            with open(
                f"/proc/{entry.name}/status",
                encoding="utf-8",
            ) as file:
                for line in file:
                    if line.startswith("VmRSS:"):
                        total += int(line.split()[1]) * 1024
                        break

        except (OSError, ValueError, IndexError):
            continue

    return total


class PeakRAMMonitor:
    def __init__(self, pgid, interval=0.2):
        self.pgid = pgid
        self.interval = interval
        self.peak_bytes = 0
        self.samples = 0
        self._stop = threading.Event()
        self._thread = None

    def _sample(self):
        while not self._stop.is_set():
            rss = group_rss_bytes(self.pgid)
            self.peak_bytes = max(self.peak_bytes, rss)
            self.samples += 1
            self._stop.wait(self.interval)

    def start(self):
        if self._thread is not None:
            raise RuntimeError("RAM 모니터 중복 시작")

        self._thread = threading.Thread(
            target=self._sample,
            daemon=True,
        )
        self._thread.start()
        return self

    def stop(self):
        self._stop.set()

        if self._thread is not None:
            self._thread.join(timeout=5)

        return {
            "peak_ram_bytes": self.peak_bytes,
            "peak_ram_gib": self.peak_bytes / (1024 ** 3),
            "ram_samples": self.samples,
        }
