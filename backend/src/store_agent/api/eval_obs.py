"""Evaluation report reader and Agent run observability endpoints."""

from __future__ import annotations

import json
import logging

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select

from store_agent.api.deps import AppContainer, get_container
from store_agent.db.models import AgentRun
from store_agent.db.session import format_dt
from store_agent.schemas import (
    AgentRunItem,
    AgentRunListResponse,
    EvalMetrics,
    EvalSummaryResponse,
    ExecutionStep,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1", tags=["observability"])


@router.get("/eval/summary", response_model=EvalSummaryResponse)
def get_eval_summary(container: AppContainer = Depends(get_container)) -> EvalSummaryResponse:
    report_path = container.settings.eval_report_path
    if not report_path.exists():
        # Return honest empty metrics when offline eval script has not been run yet
        return EvalSummaryResponse(metrics=EvalMetrics(), cases=[])

    try:
        raw = json.loads(report_path.read_text(encoding="utf-8"))
        return EvalSummaryResponse.model_validate(raw)
    except Exception as exc:
        logger.warning("Failed to parse eval report at %s: %s", report_path, exc)
        return EvalSummaryResponse(metrics=EvalMetrics(), cases=[])


@router.get("/runs", response_model=AgentRunListResponse)
def list_agent_runs(
    limit: int = Query(default=20, ge=1, le=200),
    container: AppContainer = Depends(get_container),
) -> AgentRunListResponse:
    with container.db.session_scope() as session:
        rows = list(
            session.scalars(
                select(AgentRun).order_by(AgentRun.id.desc()).limit(limit)
            ).all()
        )

    items: list[AgentRunItem] = []
    for row in rows:
        steps: list[ExecutionStep] = []
        try:
            raw_steps = json.loads(row.node_timings_json or "[]")
            if isinstance(raw_steps, list):
                steps = [ExecutionStep(**s) for s in raw_steps]
        except Exception:
            steps = []

        items.append(
            AgentRunItem(
                id=row.id,
                run_id=row.run_id,
                trace_id=row.trace_id,
                thread_id=row.thread_id,
                question=row.question,
                intent=row.intent,  # type: ignore[arg-type]
                used_llm=bool(row.used_llm),
                cache_hit=bool(row.cache_hit),
                latency_ms=float(row.latency_ms),
                steps=steps,
                status=row.status,
                created_at=format_dt(row.created_at) or "",
            )
        )

    return AgentRunListResponse(items=items)
