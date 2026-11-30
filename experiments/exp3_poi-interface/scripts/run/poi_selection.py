import math


def select_pois(nid_to_result, mode="binary", k=None, alpha=None):
    """Select POIs from VELOX evaluation results."""
    scores = {
        int(nid): float(result["score"])
        for nid, result in nid_to_result.items()
    }

    if not all(math.isfinite(score) for score in scores.values()):
        raise ValueError("Non-finite anomaly score")

    binary = [
        nid for nid, result in nid_to_result.items()
        if int(result["y_hat"]) == 1
    ]
    binary = [int(nid) for nid in binary]

    if mode == "binary":
        return sorted(binary)

    if mode == "topk":
        if k is None or isinstance(k, bool) or not isinstance(k, int) or k < 1:
            raise ValueError("Top-k requires a positive integer K")
        return sorted(
            binary,
            key=lambda nid: (-scores[nid], nid),
        )[:k]

    if mode == "dynamic":
        if alpha is None or not (0 < alpha <= 1):
            raise ValueError("Dynamic requires 0 < alpha <= 1")
        if not scores:
            return []

        max_score = max(scores.values())
        if max_score <= 0:
            return []

        threshold = alpha * max_score
        return sorted(
            nid for nid, score in scores.items()
            if score >= threshold
        )

    raise ValueError(f"Unknown POI mode: {mode}")
