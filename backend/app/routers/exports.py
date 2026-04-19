from __future__ import annotations

from fastapi import APIRouter, HTTPException

from backend.app.schemas import MarkdownExportRequest, MarkdownExportResponse, PrCommentExportRequest, PrCommentExportResponse
from backend.app.services.markdown_export import export_markdown_report
from backend.app.services.pr_comment_summary import export_pr_comment_summary
from backend.app.storage.run_store import RunStore

router = APIRouter()
store = RunStore()


@router.post("/runs/{run_id}/exports/markdown", response_model=MarkdownExportResponse)
def export_markdown(run_id: str, req: MarkdownExportRequest):
    try:
        return export_markdown_report(
            store,
            run_id,
            base_run_id=req.base_run_id,
            include_annotations=req.include_annotations,
            include_unpinned_issues=req.include_unpinned_issues,
            max_issues=req.max_issues,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/runs/{run_id}/exports/pr-comment", response_model=PrCommentExportResponse)
def export_pr_comment(run_id: str, req: PrCommentExportRequest):
    try:
        return export_pr_comment_summary(
            store,
            run_id,
            base_run_id=req.base_run_id,
            include_annotations=req.include_annotations,
            include_unpinned_issues=req.include_unpinned_issues,
            max_issues=req.max_issues,
            max_routes=req.max_routes,
            max_regressions=req.max_regressions,
            regression_only=req.regression_only,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
