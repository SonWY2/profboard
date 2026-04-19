# 06. 프로파일러 통합 계획

이 문서는 ProfBoard MVP가 외부 profiler 결과를 어떤 수준으로 실행, 보존,
정규화하는지 정의한다. 구현 세부는 adapter에 있지만, API와 저장소가 따라야
하는 계약은 이 문서를 기준으로 한다.

## 공통 계약

### 지원 수준

| profiler | ingest | attach | 지원 수준 | 비고 |
|----------|--------|--------|-----------|------|
| py-spy | yes | yes | supported | live attach의 기준 구현 |
| Austin | yes | yes | experimental | attach 후 `austin2speedscope` 변환 필요 |
| pyinstrument | yes | no | supported ingest-only | 요청 단위 wall-clock artifact ingest |
| VizTracer | yes | yes | experimental attach | Chrome trace ingest는 지원, live attach 검증은 제한적 |
| Scalene | yes | no | supported ingest-only | line-level JSON ingest |
| Memray | yes | no | runner + ingest | `/profiles/memray/run`이 capture, stats JSON, optional flamegraph를 보존 |
| Pyroscope | yes | no | optional | `PROFBOARD_ENABLE_PYROSCOPE=1`일 때만 노출 |

### 저장 경로

- raw 입력은 `runs/<run_id>/artifacts/<profiler>/` 아래에 보존한다.
- 정규화 결과는 `runs/<run_id>/normalized/*`에 저장한다.
- 모든 ingest는 `runs/<run_id>/artifacts/manifest.json`을 갱신한다.
- manifest의 artifact entry는 최소한 `path`, `kind`, `profiler`, `role`,
  `content_type`, `size_bytes`를 가진다.
- `role=profile_input`은 adapter가 실제 parse한 파일을 의미한다.
- 원본 capture와 parse 입력이 다르면 원본은 별도 role로 남긴다.

권장 manifest role:

| role | 의미 |
|------|------|
| `profile_input` | adapter가 직접 parse한 artifact |
| `capture` | profiler가 직접 생성한 원본 capture |
| `stats_export` | raw capture에서 생성한 JSON summary/export |
| `flamegraph` | 사람이 보는 derived report |
| `normalized/*` | 정규화 산출물 |

### Route correlation

Route metric은 profiler artifact 안에 route 정보가 있거나, API 요청이
request-scoped fallback context를 제공할 때 생성한다.

- pyinstrument는 artifact 최상위 `route` 필드가 있으면 sample route로 전파한다.
- VizTracer는 duration event의 `args.route`가 있으면 sample route로 전파한다.
- Pyroscope는 series label의 `route` 또는 `path`가 있을 때만 route metric을 만든다.
- `/profiles/ingest`와 `/profiles/attach` 요청은 선택적으로 `route`와 `method`를 받을 수 있다.
- 이 값은 요청 단위 context이며 raw artifact metadata 또는 `raw_metadata`가 아니다.
- adapter가 raw artifact에서 route 정보를 얻은 sample에는 artifact 정보를 우선한다.
- 요청의 `route` 또는 `method`는 route 정보가 없는 sample에만 fallback metadata로 적용한다.
- py-spy와 Austin은 현재 stack sample에 route를 주입하지 않으므로 request context가 없으면 기본 route metric은 없다.
- scenario runner는 요청 step의 선택적 `route` label을 정규화해 artifact에 넣을 수 있다.
- example FastAPI app은 `X-ProfBoard-Route` / `X-ProfBoard-Method` 응답 헤더로 canonical route label을 노출한다.
- FastAPI middleware 또는 framework-specific route wrapper로 일반화된 live app route label 자동 주입 계약은 후속 구현으로 둔다.

### 실패 처리

- profiler binary가 없으면 session status는 `failed`가 되고 error에 원인을 남긴다.
- attach 권한 부족, PID 종료, 빈 artifact, 변환 실패는 모두 `failed`로 기록한다.
- 실패한 session JSON은 `runs/<run_id>/sessions/<session_id>.json`에 남긴다.
- normalized 파일이 만들어지지 않은 실패 run은 UI에서 일반 run으로 가정하지 않는다.

---

## py-spy

목적:
- attach 기반 CPU hotspot 확인

권장 출력:
```bash
py-spy record --pid <PID> --format speedscope --duration <SECONDS> -o runs/<run_id>/artifacts/pyspy/profile.speedscope.json
```

산출물:
- `artifacts/pyspy/profile.speedscope.json`

정규화 포인트:
- speedscope stack sample -> `ProfileSample(profile_kind=cpu)`
- leaf frame -> `Symbol`
- leaf sample 비율 -> `SymbolMetric.cpu_pct`
- `cpu_pct >= 25` -> `cpu_hotspot` issue

구현 상태:
- `PySpyAdapter.parse()`가 speedscope JSON을 CPU sample, symbol metric,
  `cpu_hotspot` issue로 정규화한다.
- `POST /profiles/attach`에서 `py-spy record --pid ... --format speedscope`
  실행을 orchestration한다.
- attach 지원 수준은 `supported`이다.

Route 제한:
- py-spy artifact 자체에는 route 정보가 없으므로 기본 sample route는 `null`이다.
- `/profiles/ingest` 또는 `/profiles/attach`의 request-scoped `route`/`method`가 있으면
  route가 비어 있는 sample의 fallback metadata로만 사용한다.
- artifact 내부 stack이나 sidecar metadata로 route를 주입하는 정교한 계약은 후속 작업이다.

Manifest 계약:
- `profile_input`: `artifacts/pyspy/profile.speedscope.json`

검증:
- parser fixture: speedscope shared frame + weighted samples
- API fixture: `POST /profiles/attach` with `execute=false`
- ingest fixture: artifact 보존과 normalized file 생성

---

## Austin

목적:
- attach 기반 CPU sampling
- raw capture와 speedscope 변환 결과를 모두 보존

권장 실행:
```bash
austin -o runs/<run_id>/artifacts/austin/profile.mojo -p <PID>
austin2speedscope \
  runs/<run_id>/artifacts/austin/profile.mojo \
  runs/<run_id>/artifacts/austin/profile.speedscope.json
```

산출물:
- `artifacts/austin/profile.mojo`
- `artifacts/austin/profile.speedscope.json`

정규화 포인트:
- 변환된 speedscope stack sample -> `ProfileSample(profile_kind=cpu)`
- leaf frame -> `Symbol`
- leaf sample 비율 -> `SymbolMetric.cpu_pct`
- `cpu_pct >= 25` -> `cpu_hotspot` issue

구현 상태:
- `AustinAdapter.build_plan()`이 `austin -o ... -p <PID>` raw capture 명령을 만든다.
- `ProfileSessionManager`가 attach 완료 후 `austin2speedscope`로 변환한 뒤 ingest한다.
- `AustinAdapter.parse()`는 speedscope JSON을 읽고 profiler name만 Austin으로 보정한다.
- attach 지원 수준은 `experimental`이다.

Lifecycle 계약:
- canonical parse input은 보존된 `artifacts/austin/profile.speedscope.json`이어야 한다.
- `raw_artifact_path`는 원본 capture인 `artifacts/austin/profile.mojo`를 가리킨다.
- manifest에는 `.mojo`와 `.speedscope.json`을 모두 기록한다.
- `raw_metadata.converted_path`를 기록한다면 temp path가 아니라 보존된
  `artifacts/austin/profile.speedscope.json`이어야 한다.

Manifest 계약:
- `capture`: `artifacts/austin/profile.mojo`
- `profile_input`: `artifacts/austin/profile.speedscope.json`

Route 제한:
- 현재 Austin sample은 py-spy parser 경로를 공유하므로 `route=null`이다.
- `/profiles/ingest` 또는 `/profiles/attach`의 request-scoped `route`/`method`가 있으면
  route가 비어 있는 sample의 fallback metadata로만 사용한다.
- artifact 내부 stack이나 sidecar metadata로 route를 주입하는 정교한 계약은 py-spy와 같은 후속 작업이다.

검증:
- parser fixture: Austin용 speedscope JSON
- attach plan fixture: `austin -o ... -p <PID>`
- session fixture: 변환 성공 시 `.mojo`와 `.speedscope.json`이 모두 manifest에 남는지 확인

---

## pyinstrument

목적:
- 요청 단위 wall-clock 병목 확인

권장:
- FastAPI middleware 또는 scenario runner가 요청 실행 후 JSON renderer output을 저장한다.
- request route를 알고 있으면 artifact 최상위 `route` 필드에 기록한다.

권장 출력:
```bash
pyinstrument --renderer json -o runs/<run_id>/artifacts/pyinstrument/profile.json python <target>
```

산출물:
- `artifacts/pyinstrument/profile.json`

정규화 포인트:
- JSON frame tree -> `ProfileSample(profile_kind=wall)`
- frame duration -> `SymbolMetric.wall_ms`
- wall time share -> `wall_hotspot` issue
- artifact 최상위 `route` -> route metric

구현 상태:
- `PyInstrumentAdapter.parse()`가 JSON frame tree를 wall-clock sample과
  `SymbolMetric.wall_ms`로 정규화한다.
- attach형 profiler가 아니므로 MVP에서는 artifact ingest 대상으로만 둔다.
- 지원 수준은 `supported ingest-only`이다.

Manifest 계약:
- `profile_input`: `artifacts/pyinstrument/profile.json`

검증:
- parser fixture: nested `root_frame`
- route fixture: top-level `route`가 `normalized/route_metrics.json`에 반영되는지 확인

---

## VizTracer

목적:
- async 흐름과 duration timeline 분석

권장 출력:
```bash
viztracer -o runs/<run_id>/artifacts/viztracer/trace.json python <target>
```

Attach plan:
```bash
viztracer --attach <PID> -o runs/<run_id>/artifacts/viztracer/trace.json -t <SECONDS>
```

산출물:
- `artifacts/viztracer/trace.json`

정규화 포인트:
- Chrome trace `X` duration event -> `ProfileSample(profile_kind=wall)`
- event duration -> `SymbolMetric.wall_ms`
- event file/line -> `LineMetric.wall_ms`
- `args.route` -> route metric

구현 상태:
- `VizTracerAdapter.parse()`가 Chrome trace duration event를 wall-clock sample,
  symbol metric, line metric으로 정규화한다.
- `VizTracerAdapter.build_plan()`은 attach command를 만들 수 있다.
- `/profiles/attach`에서도 adapter flag 때문에 실행 가능하지만, 운영 검증 수준은
  `experimental attach`이다.

Manifest 계약:
- `profile_input`: `artifacts/viztracer/trace.json`

검증:
- parser fixture: `traceEvents`의 `ph=X`
- route fixture: event `args.route`
- attach smoke fixture: `tests/test_viztracer_smoke.py`가 profiler binary와 대상 PID가 있는 환경에서만 수행한다.

---

## Scalene

목적:
- line CPU / memory / leak risk 확인

권장 출력:
```bash
scalene run -o runs/<run_id>/artifacts/scalene/scalene.json <target>
```

산출물:
- `artifacts/scalene/scalene.json`

정규화 포인트:
- file path + line no -> `LineMetric`
- CPU 계열 값 -> `LineMetric.cpu_pct`
- memory/alloc 계열 값 -> `LineMetric.alloc_mb`
- leak 계열 값 -> `LineMetric.leak_score`
- line pressure -> `line_hotspot` issue

구현 상태:
- `ScaleneAdapter.parse()`가 line-level JSON을 `LineMetric`과 line hotspot issue로 정규화한다.
- JSON key 변동을 고려해 `cpu_pct`, `n_cpu_percent_python`, `n_cpu_percent_c`,
  `memory_mb`, `alloc_mb`, `leak_score`, `copy_mb_per_s` 계열을 수용한다.
- 지원 수준은 `supported ingest-only`이다.

MVP schema 제한:
- `LineMetric`에는 `python_cpu_pct`, `native_cpu_pct`, `copy_mb_per_s`를 보존하는
  optional 필드가 있다.
- GPU time과 system time은 아직 `LineMetric`에서 별도 필드로 보존하지 않는다.
- 원본 세부 값이 더 필요하면 raw Scalene JSON을 manifest의 `profile_input`으로 다시 조회한다.

Manifest 계약:
- `profile_input`: `artifacts/scalene/scalene.json`

검증:
- parser fixture: `files.*.lines` shape
- key compatibility fixture: `cpu_pct`, `n_cpu_percent_python`, memory/leak 계열 alias

---

## Memray

목적:
- allocation hotspot, peak memory, native extension memory 확인

권장 실행:
```bash
memray run -o runs/<run_id>/artifacts/memray/memray.bin <python-target> [args]
memray stats --json -f -o runs/<run_id>/artifacts/memray/memray.stats.json runs/<run_id>/artifacts/memray/memray.bin
memray flamegraph -f -o runs/<run_id>/artifacts/memray/flamegraph.html runs/<run_id>/artifacts/memray/memray.bin
```

산출물:
- `artifacts/memray/memray.bin`
- `artifacts/memray/memray.stats.json`
- `artifacts/memray/flamegraph.html` optional

정규화 포인트:
- stats JSON allocation stack -> `ProfileSample(profile_kind=alloc)`
- allocation leaf -> `Symbol`
- allocation size -> `SymbolMetric.alloc_mb`
- allocation location -> `LineMetric.alloc_mb`
- allocation pressure -> `alloc_hotspot` issue

구현 상태:
- `MemrayAdapter.parse()`는 `memray stats --json` 결과만 정규화한다.
- `.bin` capture를 직접 parse하지 않으며 `.bin` ingest는 `ValueError`로 실패한다.
- `POST /profiles/memray/run`은 `.bin`, stats JSON, flamegraph를 같은 run 아래에 보존하고 manifest에 기록한다.
- 지원 수준은 `runner + ingest`이다.

Runner workflow 계약:
- adapter의 canonical parse input은 `artifacts/memray/memray.stats.json`이다.
- runner의 `raw_artifact_path`와 `source_artifact_path`는 기존 ingest 계약에 맞춰
  adapter parse input인 `artifacts/memray/memray.stats.json`이다.
- 원본 capture인 `artifacts/memray/memray.bin`은 manifest artifact entry
  `role=capture`로 보존한다.
- `/profiles/ingest`로 stats JSON만 수동 ingest하는 경우에는 `.bin`과 flamegraph를
  `additional_artifacts`로 넘긴 호출자만 manifest에 함께 기록할 수 있다.
- `/profiles/memray/run`은 `memray run`, `memray stats --json`, optional
  `memray flamegraph`를 순서대로 실행하고, 성공한 artifact를 모두 manifest에 기록한다.
- `command`는 shell을 거치지 않고 `memray run` 옵션 뒤에 붙는 Python target argv로 해석한다.

Manifest 계약:
- `capture`: `artifacts/memray/memray.bin`
- `profile_input`: `artifacts/memray/memray.stats.json`
- `flamegraph`: `artifacts/memray/flamegraph.html` optional

검증:
- parser fixture: `largest_allocations_by_size` 또는 compatible stats JSON
- failure fixture: `.bin`을 직접 parse하면 실패
- runner fixture: `.bin`, stats JSON, optional flamegraph가 모두 manifest에 남는지 확인

---

## Pyroscope (optional)

목적:
- long-running local history / diff flame
- 여러 run을 remote profile store에서 가져와 file-based store와 비교

사용 시점:
- baseline 비교가 자주 필요할 때
- 여러 run을 서버형으로 모으고 싶을 때

주의:
- MVP의 primary store는 file-based이다.
- Pyroscope는 옵션 backend이다.
- 기본 `/profiles/adapters` 응답에는 노출하지 않는다.
- `PROFBOARD_ENABLE_PYROSCOPE=1`일 때만 추가 노출한다.

Descriptor:
```json
{
  "name": "pyroscope",
  "supports_attach": false,
  "supports_ingest": true,
  "backend_kind": "remote_profile_store",
  "optional": true,
  "configured": true
}
```

정규화 계약:
- `PyroscopeAdapter.parse(artifact_path, run_id)`는 JSON export를 `NormalizedProfile`로 변환한다.
- manifest는 `profiler=pyroscope`와 raw artifact role `profile_input`을 유지한다.
- `raw_metadata`는 `backend`, `app_name`, `query`, `from`, `until`,
  `profile_type`만 보존한다.
- credentials, token, endpoint secret은 저장하지 않는다.
- route metrics는 labels에 `route` 또는 `path`가 있을 때만 생성한다.

Manifest 계약:
- `profile_input`: Pyroscope JSON export

검증:
- registry fixture: env var가 없으면 adapter 목록에 없음
- registry fixture: `PROFBOARD_ENABLE_PYROSCOPE=1`이면 descriptor 추가
- parser fixture: series stack, sanitized metadata, route/path labels

---

## 다음 통합 순서

1. Austin manifest lifecycle을 보존된 converted artifact 기준으로 정리한다.
2. Memray runner/API는 구현되었으므로 실제 target command를 대상으로 smoke 검증하고, 필요하면 stats export / flamegraph role을 sidecar schema로 승격한다.
3. route-aware profiling 고도화를 위해 FastAPI middleware 또는 framework-specific route wrapper가 live app 요청에 route label을 자동 주입하도록 계약을 확장한다.
4. VizTracer live attach는 실제 PID smoke로 검증했으므로, 결과를 보고 `experimental`에서 `supported`로 승격할지 결정한다.
5. Scalene의 Python/native/copy 세부 지표가 필요하면 `LineMetric` 확장 또는 raw detail sidecar schema를 설계한다.
