# 06. 프로파일러 통합 계획

## py-spy
목적:
- attach 기반 CPU hotspot 확인

권장 출력:
```bash
py-spy record --pid <PID> --format speedscope -o runs/<run_id>/artifacts/pyspy/profile.speedscope.json
```

정규화 포인트:
- stack -> ProfileSample
- leaf/top frame -> SymbolMetric cpu_pct 집계

구현 상태:
- `PySpyAdapter.parse()`가 speedscope JSON을 읽어 CPU `ProfileSample`, `SymbolMetric`, `cpu_hotspot` issue로 정규화한다.
- `POST /profiles/attach`에서 `py-spy record --pid ... --format speedscope` 실행을 orchestration한다.

---

## Austin
목적:
- attach 기반 CPU sampling
- raw capture와 speedscope 변환을 분리해 보존

산출물:
- `artifacts/austin/profile.mojo`
- `artifacts/austin/profile.speedscope.json`

정규화 포인트:
- stack -> ProfileSample
- leaf/top frame -> SymbolMetric cpu_pct 집계

구현 상태:
- `AustinAdapter.build_plan()`가 `austin -o ... -p <PID>` raw capture 명령을 만든다.
- `ProfileSessionManager`가 attach 완료 후 `austin2speedscope`로 Speedscope JSON으로 변환한 뒤 ingest한다.
- raw `.mojo` 캡처는 run artifact로 보존하고, normalized ingest는 Speedscope JSON을 사용한다.

---

## pyinstrument
목적:
- 요청 단위 wall-clock 병목 확인

권장:
- FastAPI middleware 또는 특정 시나리오 요청 시 renderer=json 출력

산출물:
- `artifacts/pyinstrument/profile.json`

정규화 포인트:
- request route
- wall time
- frame tree

구현 상태:
- `PyInstrumentAdapter.parse()`가 JSON frame tree를 wall-clock `ProfileSample`과 `SymbolMetric.wall_ms`로 정규화한다.
- attach형 profiler가 아니므로 MVP에서는 artifact ingest 대상으로만 둔다.

---

## VizTracer
목적:
- async 흐름 / 타임라인 분석

산출물:
- `artifacts/viztracer/trace.json`

정규화 포인트:
- duration event
- coroutine path
- function timeline

구현 상태:
- `VizTracerAdapter.parse()`가 Chrome trace `X` duration event를 wall-clock sample, symbol metric, line metric으로 정규화한다.
- adapter plan은 `viztracer --attach <pid> -o ... -t <seconds>` 형태를 지원하지만, live attach endpoint는 py-spy 우선으로 검증한다.

---

## Scalene
목적:
- line CPU / memory / copy / leak risk

권장:
- JSON output 저장

정규화 포인트:
- file_path
- line_no
- cpu_pct
- python vs native time
- memory / copy volume

구현 상태:
- `ScaleneAdapter.parse()`가 line-level JSON을 `LineMetric`과 line hotspot issue로 정규화한다.
- JSON key 변동을 고려해 `cpu_pct`, `n_cpu_percent_python`, `memory_mb`, `alloc_mb`, `leak_score` 계열을 수용한다.

---

## Memray
목적:
- allocation / peak memory / native extension memory

산출물:
- `memray.bin`
- flamegraph html
- summary export

정규화 포인트:
- peak alloc path
- allocation hotspot
- leak 의심 구간

구현 상태:
- `MemrayAdapter.parse()`는 `memray stats --json` 결과를 allocation sample, symbol metric, line metric, allocation issue로 정규화한다.
- `.bin` capture는 raw artifact로 보존하되 직접 parse하지 않는다. ingest 전 `memray stats --json -o <stats.json> <memray.bin>` export가 필요하다.

---

## Pyroscope (optional)
목적:
- long-running local history / diff flame

사용 시점:
- baseline 비교가 자주 필요할 때
- 여러 run을 서버형으로 모으고 싶을 때

주의:
- MVP의 primary store는 file-based
- Pyroscope는 옵션 백엔드
- 기본 `/profiles/adapters` 응답에는 노출하지 않는다.
- `PROFBOARD_ENABLE_PYROSCOPE=1`일 때만 추가 노출되며, 이때 descriptor는 `name=pyroscope`, `supports_attach=false`, `supports_ingest=true`, `backend_kind=remote_profile_store`, `optional=true`, `configured=true` 이다.

정규화 계약:
- `PyroscopeAdapter.parse(artifact_path, run_id)`는 raw export를 먼저 보존한 뒤 `NormalizedProfile`로 변환한다.
- manifest는 `profiler=pyroscope`와 raw artifact role `profile_input`을 유지한다.
- `raw_metadata`는 `backend`, `app_name`, `query`, `from`, `until`, `profile_type`만 보존하고 credentials는 저장하지 않는다.
- route metrics는 labels에 `route` 또는 `path`가 있을 때만 생성한다.
