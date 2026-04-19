from __future__ import annotations

import ast
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from backend.app.services.scoring import compute_hot_score, severity_from_score


ROUTE_DECORATORS = {"get", "post", "put", "patch", "delete"}


@dataclass
class FunctionInfo:
    name: str
    qualname: str
    file_path: str
    kind: str
    start_line: int
    end_line: int
    complexity: int = 1
    call_count: int = 0
    route_path: str | None = None
    tags: list[str] = field(default_factory=list)


class ComplexityVisitor(ast.NodeVisitor):
    def __init__(self) -> None:
        self.complexity = 1
        self.call_count = 0

    def visit_Call(self, node: ast.Call) -> Any:
        self.call_count += 1
        self.generic_visit(node)

    def visit_If(self, node: ast.If) -> Any:
        self.complexity += 1
        self.generic_visit(node)

    def visit_For(self, node: ast.For) -> Any:
        self.complexity += 1
        self.generic_visit(node)

    def visit_AsyncFor(self, node: ast.AsyncFor) -> Any:
        self.complexity += 1
        self.generic_visit(node)

    def visit_While(self, node: ast.While) -> Any:
        self.complexity += 1
        self.generic_visit(node)

    def visit_Try(self, node: ast.Try) -> Any:
        self.complexity += 1
        self.generic_visit(node)

    def visit_BoolOp(self, node: ast.BoolOp) -> Any:
        self.complexity += 1
        self.generic_visit(node)

    def visit_ListComp(self, node: ast.ListComp) -> Any:
        self.complexity += 1
        self.generic_visit(node)


class StaticAnalyzer:
    def __init__(self) -> None:
        self.symbols: list[dict[str, Any]] = []
        self.edges: list[dict[str, Any]] = []
        self.issues: list[dict[str, Any]] = []
        self.symbol_metrics: list[dict[str, Any]] = []
        self.line_metrics: list[dict[str, Any]] = []

    def analyze(self, module_path: str | Path, run_id: str | None = None) -> dict[str, Any]:
        base = Path(module_path).resolve()
        if not base.exists():
            raise FileNotFoundError(f"module_path not found: {base}")

        functions: list[FunctionInfo] = []
        module_symbol_ids: dict[str, str] = {}
        function_symbol_ids: dict[str, str] = {}
        py_files = sorted([p for p in base.rglob("*.py") if ".venv" not in p.parts and "__pycache__" not in p.parts])

        for file_path in py_files:
            rel = str(file_path.relative_to(base))
            module_id = f"mod::{rel}"
            module_symbol_ids[rel] = module_id
            self.symbols.append(
                {
                    "symbol_id": module_id,
                    "name": file_path.stem,
                    "qualname": rel,
                    "file_path": rel,
                    "kind": "module",
                    "start_line": 1,
                    "end_line": 1,
                    "tags": [],
                }
            )

            tree = ast.parse(file_path.read_text(encoding="utf-8"), filename=str(file_path))
            self._collect_import_edges(rel, tree)
            functions.extend(self._collect_functions(rel, tree))

        for f in functions:
            symbol_id = f"sym::{f.qualname}"
            function_symbol_ids[f.qualname] = symbol_id
            self.symbols.append(
                {
                    "symbol_id": symbol_id,
                    "name": f.name,
                    "qualname": f.qualname,
                    "file_path": f.file_path,
                    "kind": "route" if f.route_path else f.kind,
                    "start_line": f.start_line,
                    "end_line": f.end_line,
                    "tags": f.tags,
                }
            )
            self.edges.append(
                {
                    "src_symbol_id": module_symbol_ids[f.file_path],
                    "dst_symbol_id": symbol_id,
                    "edge_kind": "contains",
                }
            )

            complexity_score = min(100.0, f.complexity * 6.5)
            call_score = min(100.0, f.call_count * 4.0)
            span = max(1, f.end_line - f.start_line + 1)
            span_score = min(100.0, span * 1.2)

            hot_score = compute_hot_score(
                cpu_pct=complexity_score * 0.35,
                wall_ms=call_score * 0.6,
                alloc_mb=0,
                invocations=min(500, f.call_count * 12),
                regression_delta_pct=max(0.0, complexity_score - 30.0),
            )
            self.symbol_metrics.append(
                {
                    "symbol_id": symbol_id,
                    "cpu_pct": round(complexity_score * 0.35, 2),
                    "wall_ms": round(call_score * 0.6, 2),
                    "alloc_mb": 0.0,
                    "invocations": min(500, f.call_count * 12),
                    "hot_score": hot_score,
                }
            )

            if f.complexity >= 8:
                score = min(95.0, 50 + f.complexity * 4.2)
                self.issues.append(
                    {
                        "run_id": run_id or "static_run",
                        "issue_kind": "complexity_hotspot",
                        "target_type": "function",
                        "target_ref": f.qualname,
                        "score": round(score, 2),
                        "severity": severity_from_score(score),
                        "summary": f"복잡도가 높은 함수입니다. complexity={f.complexity}",
                        "evidence": {"complexity": f.complexity, "call_count": f.call_count},
                    }
                )
            if span >= 60:
                score = min(90.0, 45 + span * 0.6)
                self.issues.append(
                    {
                        "run_id": run_id or "static_run",
                        "issue_kind": "large_function",
                        "target_type": "function",
                        "target_ref": f.qualname,
                        "score": round(score, 2),
                        "severity": severity_from_score(score),
                        "summary": f"함수 길이가 큽니다. span={span} lines",
                        "evidence": {"line_span": span},
                    }
                )
            if f.route_path and f.call_count >= 8:
                score = min(88.0, 40 + f.call_count * 4.0)
                self.issues.append(
                    {
                        "run_id": run_id or "static_run",
                        "issue_kind": "heavy_route_handler",
                        "target_type": "route",
                        "target_ref": f"{f.route_path} -> {f.qualname}",
                        "score": round(score, 2),
                        "severity": severity_from_score(score),
                        "summary": f"route handler 내부 호출이 많습니다. call_count={f.call_count}",
                        "evidence": {"route_path": f.route_path, "call_count": f.call_count},
                    }
                )

        summary = {
            "cpu_total_pct": round(sum(x["cpu_pct"] for x in self.symbol_metrics), 2),
            "peak_alloc_mb": 0.0,
            "p95_ms": round(sum(x["wall_ms"] for x in self.symbol_metrics[:5]), 2),
            "total_issues": len(self.issues),
        }
        return {
            "meta": {
                "run_id": run_id or f"static_{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}",
                "label": run_id or "static_analysis",
                "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "scenario": "static_analysis",
                "target": str(base),
                "git_sha": None,
                "baseline_of": None,
                "tools_used": ["static_analyzer"],
            },
            "summary": summary,
            "symbols": self.symbols,
            "edges": self.edges,
            "symbol_metrics": self.symbol_metrics,
            "line_metrics": self.line_metrics,
            "profile_samples": [],
            "issues": self.issues,
        }

    def _collect_import_edges(self, rel_path: str, tree: ast.AST) -> None:
        module_id = f"mod::{rel_path}"
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    self.edges.append(
                        {
                            "src_symbol_id": module_id,
                            "dst_symbol_id": f"ext::{alias.name}",
                            "edge_kind": "import",
                        }
                    )
            elif isinstance(node, ast.ImportFrom):
                target = node.module or "relative"
                self.edges.append(
                    {
                        "src_symbol_id": module_id,
                        "dst_symbol_id": f"ext::{target}",
                        "edge_kind": "import",
                    }
                )

    def _collect_functions(self, rel_path: str, tree: ast.AST) -> list[FunctionInfo]:
        results: list[FunctionInfo] = []

        class Visitor(ast.NodeVisitor):
            def __init__(self, outer: "StaticAnalyzer") -> None:
                self.outer = outer
                self.class_stack: list[str] = []

            def visit_ClassDef(self, node: ast.ClassDef) -> Any:
                self.class_stack.append(node.name)
                self.generic_visit(node)
                self.class_stack.pop()

            def visit_FunctionDef(self, node: ast.FunctionDef) -> Any:
                results.append(self._make_info(node, async_fn=False))
                self.generic_visit(node)

            def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> Any:
                results.append(self._make_info(node, async_fn=True))
                self.generic_visit(node)

            def _make_info(self, node: ast.AST, async_fn: bool) -> FunctionInfo:
                cv = ComplexityVisitor()
                cv.visit(node)
                route_path = None
                tags: list[str] = []
                decorators = getattr(node, "decorator_list", []) or []
                for dec in decorators:
                    func_name = None
                    if isinstance(dec, ast.Call):
                        if isinstance(dec.func, ast.Attribute):
                            func_name = dec.func.attr
                            if func_name in ROUTE_DECORATORS and dec.args and isinstance(dec.args[0], ast.Constant):
                                route_path = str(dec.args[0].value)
                    elif isinstance(dec, ast.Attribute):
                        func_name = dec.attr
                    if func_name in ROUTE_DECORATORS:
                        tags.append("route")
                name = getattr(node, "name")
                qual = ".".join([*self.class_stack, name]) if self.class_stack else name
                return FunctionInfo(
                    name=name,
                    qualname=f"{rel_path}::{qual}",
                    file_path=rel_path,
                    kind="method" if self.class_stack else ("function" if not async_fn else "function"),
                    start_line=getattr(node, "lineno", 1),
                    end_line=getattr(node, "end_lineno", getattr(node, "lineno", 1)),
                    complexity=cv.complexity,
                    call_count=cv.call_count,
                    route_path=route_path,
                    tags=tags,
                )

        Visitor(self).visit(tree)
        return results
