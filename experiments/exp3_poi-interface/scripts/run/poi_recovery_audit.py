"""Read-only audit of POI experiment recovery states."""

import argparse
import json
from pathlib import Path

from poi_run_state import latest_states

BLOCKED = {
    "RUNNING",
    "INTERRUPTED",
    "JOB_FAILED",
    "CRITICAL",
    "RESOURCE_WAIT",
}


def audit_state_file(path):
    path = Path(path)

    if path.is_symlink():
        raise RuntimeError("CRITICAL: 상태 파일 심볼릭 링크")

    if not path.exists():
        return {
            "status": "NEW",
            "jobs": [],
            "requires_review": False,
        }

    if not path.is_file():
        raise RuntimeError("CRITICAL: 상태 파일 형식 오류")

    states = latest_states(path)
    jobs = []

    for (dataset, seed, strategy), record in sorted(
        states.items()
    ):
        state = record.get("state")
        detail = record.get("detail") or {}

        if state == "COMPLETED":
            action = "REVALIDATE_BEFORE_SKIP"
        elif state == "RETRY_APPROVED":
            action = "RETRY_APPROVED"
        elif state in BLOCKED:
            action = "MANUAL_REVIEW_REQUIRED"
        else:
            action = "UNKNOWN_STATE_REVIEW_REQUIRED"

        jobs.append({
            "dataset": dataset,
            "seed": seed,
            "strategy": strategy,
            "state": state,
            "action": action,
            "artifact": detail.get("artifact"),
            "error": detail.get("error"),
        })

    blocked = [
        item for item in jobs
        if item["action"] not in (
            "REVALIDATE_BEFORE_SKIP", "RETRY_APPROVED"
        )
    ]

    return {
        "status": "REVIEW_REQUIRED" if blocked else "AUDITED",
        "requires_review": bool(blocked),
        "jobs": jobs,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--state", required=True, type=Path)
    args = parser.parse_args()

    result = audit_state_file(args.state)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
