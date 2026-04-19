# Example FastAPI App

ProfBoard 정적 분석과 demo run 생성을 위한 예제 앱입니다.
의도적으로 아래와 같은 특성을 넣었습니다.

- `/v1/search` route
- orchestration 함수 `search`
- CPU hotspot 후보 `rerank_candidates`
- allocation hotspot 후보 `build_embedding_batch`
- leak risk 후보 `append_embedding_cache`
