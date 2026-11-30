#!/usr/bin/env python3
"""Generate a POI command without executing an experiment."""
import argparse
import json
from pathlib import Path
from poi_command import build_command

DATASETS = {
    "cadets": "CADETS_E3",
    "theia": "THEIA_E3",
    "clearscope": "CLEARSCOPE_E3",
}

p = argparse.ArgumentParser()
p.add_argument("--dataset", choices=DATASETS, required=True)
p.add_argument("--seed", type=int, choices=range(5), required=True)
p.add_argument("--strategy", choices=["binary", "topk", "dynamic"], required=True)
p.add_argument("--lr", type=float, required=True)
p.add_argument("--hid", type=int, required=True)
p.add_argument("--emb-dim", type=int, required=True)
p.add_argument("--time-window", type=int, required=True)
p.add_argument("--output", type=Path, required=True)
a = p.parse_args()

params = {
    "lr": a.lr,
    "hid": a.hid,
    "out_dim": a.hid,
    "emb_dim": a.emb_dim,
    "time_window": a.time_window,
    "dropout": 0.3,
    "epochs": 12,
}

_, command = build_command({
    "dataset": DATASETS[a.dataset],
    "seed": a.seed,
    "strategy": a.strategy,
}, params)

if a.output.exists() or a.output.is_symlink():
    raise RuntimeError("기존 파일 덮어쓰기 금지")

a.output.parent.mkdir(parents=True, exist_ok=True)
with a.output.open("x", encoding="utf-8") as f:
    json.dump(command, f, ensure_ascii=False, indent=2)

print("[PASS] 실행 명령 생성 완료 (실험 미실행)")
