from __future__ import annotations

_EMBEDDING_CACHE: list[list[float]] = []


def append_embedding_cache(batch: list[list[float]]) -> int:
    # 메모리 누수/누적의 예시를 만들기 위한 단순 코드
    for item in batch:
        _EMBEDDING_CACHE.append(item)
    return len(_EMBEDDING_CACHE)
