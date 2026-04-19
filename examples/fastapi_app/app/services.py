from __future__ import annotations

from math import sqrt
from random import random

from .cache import append_embedding_cache


def build_embedding_batch(query: str, count: int = 128) -> list[list[float]]:
    batch: list[list[float]] = []
    for _ in range(count):
        row = []
        for i in range(64):
            row.append((len(query) * 0.3 + i * 0.07 + random()) / 10)
        batch.append(row)
    return batch


def score_candidate(candidate: dict, embedding: list[float], weight: float) -> float:
    score = 0.0
    for i, value in enumerate(embedding[:32]):
        score += sqrt(value + 0.0001) * ((candidate["base"] + i) % 7) * weight
        if i % 5 == 0:
            score += value * 0.3
        if value > 1.4 and i % 3 == 0:
            score -= value * 0.1
    return score


def rerank_candidates(candidates: list[dict], embedding_batch: list[list[float]]) -> list[dict]:
    scored = []
    for emb in embedding_batch[:16]:
        local_scores = []
        for cand in candidates:
            weight = 1.0
            if cand["group"] == "premium":
                weight += 0.3
            if cand["ctr"] > 0.5:
                weight += 0.2
            if cand["fresh"] > 20:
                weight -= 0.1

            score = score_candidate(cand, emb, weight)

            if cand["quality"] > 80 and score > 40:
                score *= 1.03
            elif cand["quality"] < 20:
                score *= 0.97

            local_scores.append(
                {
                    "id": cand["id"],
                    "group": cand["group"],
                    "score": score,
                }
            )

        local_scores.sort(key=lambda x: x["score"], reverse=True)
        scored.extend(local_scores[:12])

    scored.sort(key=lambda x: x["score"], reverse=True)
    return scored[:20]


def search(query: str) -> dict:
    candidates = [
        {"id": i, "base": (i * 7) % 13, "group": "premium" if i % 3 == 0 else "standard", "ctr": (i % 9) / 10, "fresh": i, "quality": 100 - i}
        for i in range(120)
    ]
    embedding_batch = build_embedding_batch(query)
    append_embedding_cache(embedding_batch)
    ranked = rerank_candidates(candidates, embedding_batch)
    return {
        "query": query,
        "results": ranked,
        "count": len(ranked),
    }
