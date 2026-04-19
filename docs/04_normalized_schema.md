# 04. 정규화 스키마

## RunMeta
```json
{
  "run_id": "demo_target",
  "label": "demo_target",
  "created_at": "2026-04-18T10:30:00",
  "scenario": "search_smoke",
  "target": "uvicorn app.main:app",
  "git_sha": "abc1234",
  "baseline_of": null,
  "tools_used": ["mock_pyspy", "mock_pyinstrument", "mock_scalene", "mock_memray"]
}
```

## Symbol
```json
{
  "symbol_id": "sym_rerank",
  "name": "rerank_candidates",
  "qualname": "app.services.py::rerank_candidates",
  "file_path": "examples/fastapi_app/app/services.py",
  "kind": "function",
  "start_line": 36,
  "end_line": 69,
  "tags": ["cpu_hot"]
}
```

## Edge
```json
{
  "src_symbol_id": "sym_search_route",
  "dst_symbol_id": "sym_search",
  "edge_kind": "route_to_handler"
}
```

## SymbolMetric
```json
{
  "symbol_id": "sym_rerank",
  "cpu_pct": 41.2,
  "wall_ms": 73.1,
  "alloc_mb": 12.4,
  "invocations": 200,
  "hot_score": 91.2
}
```

## LineMetric
```json
{
  "file_path": "examples/fastapi_app/app/services.py",
  "line_no": 53,
  "cpu_pct": 18.1,
  "python_cpu_pct": 12.4,
  "native_cpu_pct": 5.7,
  "copy_mb_per_s": 14.2,
  "wall_ms": 9.7,
  "alloc_mb": 64.0,
  "leak_score": 0.87
}
```

## RouteMetric
```json
{
  "route": "/v1/search",
  "method": "GET",
  "request_count": 5,
  "p50_ms": 41.0,
  "p95_ms": 41.0,
  "p99_ms": 41.0,
  "max_ms": 41.0,
  "cpu_pct": 100.0,
  "wall_ms": 41.0,
  "alloc_mb": 28.0,
  "sample_count": 5,
  "error_count": 0,
  "issue_count": 1,
  "hot_score": 40.79,
  "source_profiler": null,
  "scenario": null
}
```

## ProfileSample
```json
{
  "profile_kind": "cpu",
  "stack": [
    "request:/v1/search",
    "search_endpoint",
    "search",
    "rerank_candidates",
    "score_candidate"
  ],
  "value": 120,
  "unit": "samples",
  "route": "/v1/search"
}
```

## Issue
```json
{
  "run_id": "demo_target",
  "issue_kind": "cpu_hotspot",
  "target_type": "function",
  "target_ref": "app.services.py::rerank_candidates",
  "score": 91.2,
  "severity": "high",
  "summary": "CPU share increased in rerank_candidates",
  "evidence": {
    "cpu_pct": 41.2,
    "delta_pct": 18.7
  }
}
```

## IssueAnnotation
```json
{
  "issue_key": "issue:v1:cpu_hotspot:function:encoded_ref:digest",
  "issue_kind": "cpu_hotspot",
  "target_type": "function",
  "target_ref": "app.services.py::rerank_candidates",
  "note": "Investigate before PR merge",
  "status": "open",
  "labels": ["regression"],
  "pinned": true,
  "created_at": "2026-04-18T10:05:00+00:00",
  "updated_at": "2026-04-18T10:10:00+00:00"
}
```

메모:
- `runs/<run_id>/normalized/issue_annotations.json`은 `issue_key`를 키로 하는 object map이다.
- `issues.json`에는 원본 issue가 유지되고, annotation은 별도 파일에 저장된다.

## GitChangedFile
```json
{
  "path": "app/module.py",
  "status": "modified",
  "additions": 4,
  "deletions": 1,
  "previous_path": null
}
```

## GitDiffSummary
```json
{
  "run_id": "demo_target",
  "base_run_id": "demo_base",
  "repo_root": "/abs/repo",
  "base_sha": "abc123",
  "head_sha": "def456",
  "computed": true,
  "reason": "target meta baseline_of",
  "changed_files": [
    {
      "path": "app/module.py",
      "status": "modified",
      "additions": 4,
      "deletions": 1,
      "previous_path": null
    }
  ],
  "changed_file_paths": ["app/module.py"],
  "changed_symbol_ids": ["sym::value"],
  "changed_symbol_qualnames": ["app.module::value"],
  "changed_file_count": 1,
  "changed_symbol_count": 1
}
```

## ArtifactManifestEntry
```json
{
  "path": "runs/demo_target/artifacts/reports/profboard-summary.md",
  "kind": "report",
  "profiler": null,
  "role": "markdown_export",
  "content_type": "text/markdown",
  "size_bytes": 4096
}
```

Report artifacts use `role` to distinguish export surfaces. The full markdown report uses
`markdown_export`; the PR comment summary uses `pr_comment_export` and is stored at
`artifacts/reports/profboard-pr-comment.md`.

## ArtifactManifest
```json
{
  "manifest_version": 1,
  "profiler": "py-spy",
  "raw_artifact_path": ".../runs/search_pyspy_001/artifacts/pyspy/profile.speedscope.json",
  "source_artifact_path": "/abs/path/profile.speedscope.json",
  "raw_metadata": {
    "artifact_path": "/abs/path/profile.speedscope.json"
  },
  "artifacts": [
    {
      "path": ".../runs/search_pyspy_001/artifacts/pyspy/profile.speedscope.json",
      "kind": "raw",
      "profiler": "py-spy",
      "role": "profile_input",
      "content_type": "application/json",
      "size_bytes": 1234
    }
  ],
  "generated_at": "2026-04-18T10:00:00+00:00",
  "normalized_files": [
    "normalized/summary.json",
    "normalized/route_metrics.json",
    "normalized/issue_annotations.json"
  ]
}
```

---

## score 계산 예시

```text
hot_score =
  0.35 * cpu_share_norm
+ 0.20 * wall_share_norm
+ 0.15 * alloc_norm
+ 0.20 * regression_norm
+ 0.10 * invocation_norm
```

메모:
- 지금 MVP에서는 값 범위를 0~100으로 스케일링
- 이후 실 profiler ingest 시 percentile 기반 정규화 권장
