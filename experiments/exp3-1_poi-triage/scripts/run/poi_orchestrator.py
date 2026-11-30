"""POI experiment orchestration with calibration checkpoint."""

from poi_execution_gate import check_execution_gate

STRATEGIES = ("binary", "topk", "dynamic")
SEEDS = tuple(range(5))


def verify_plan(jobs):
    expected = [
        (strategy, seed)
        for strategy in STRATEGIES
        for seed in SEEDS
    ]

    actual = [
        (job["strategy"], job["seed"])
        for job in jobs
    ]

    if actual != expected:
        raise RuntimeError(
            "CRITICAL: 실행 순서 또는 Seed 누락·중복"
        )

    datasets = {job["dataset"] for job in jobs}
    if len(datasets) != 1:
        raise RuntimeError("CRITICAL: 데이터셋 혼합")

    artifacts = {}

    for job in jobs:
        seed = job["seed"]
        artifact = job["artifact_dir"]

        if seed in artifacts and artifacts[seed] != artifact:
            raise RuntimeError(
                "CRITICAL: 동일 Seed의 캐시 경로 불일치"
            )

        artifacts[seed] = artifact

    return True


def orchestrate(jobs, execute_job, after_strategy=None):
    """
    execute_job(job): verified executor callback
    after_strategy(strategy, results): optional completion callback

    No experiment starts unless an executor is supplied.
    """
    verify_plan(jobs)

    all_results = {}

    for strategy in STRATEGIES:
        selected = [
            job for job in jobs
            if job["strategy"] == strategy
        ]

        results = []

        for job in selected:
            # Enforce calibration at execution time.
            check_execution_gate(job)

            print(
                f"[START] {job['dataset']} "
                f"{strategy} Seed {job['seed']}",
                flush=True,
            )

            result = execute_job(job)

            if result.get("status") not in (
                "COMPLETED", "SKIPPED"
            ):
                raise RuntimeError(
                    "CRITICAL: 검증되지 않은 작업 결과"
                )

            results.append(result)

        if len(results) != 5:
            raise RuntimeError("CRITICAL: Seed 5개 미완료")

        all_results[strategy] = results

        print(
            f"[TYPE COMPLETE] {strategy}: 5 Seeds",
            flush=True,
        )

        if after_strategy is not None:
            after_strategy(strategy, results)

        # CADETS Binary 이후 승인된 K/alpha가 없으면
        # 다음 전략이 시작되지 않도록 차단한다.
        if (
            strategy == "binary"
        ):
            try:
                check_execution_gate({
                    "dataset": selected[0]["dataset"],
                    "seed": 0,
                    "strategy": "topk",
                })
            except RuntimeError as exc:
                print(
                    "[CALIBRATION PENDING] "
                    "Binary 완료 후 K/alpha 보정·승인 필요",
                    flush=True,
                )
                return {
                    "status": "WAITING_FOR_CALIBRATION",
                    "results": all_results,
                    "reason": str(exc),
                }

    return {
        "status": "COMPLETED",
        "results": all_results,
    }
