"""LangGraph StoreAgentState TypedDict definition (JSON-serializable for SqliteSaver)."""

from __future__ import annotations

from typing import Any, TypedDict


class StoreAgentState(TypedDict, total=False):
    # Input metadata
    run_id: str
    trace_id: str
    thread_id: str
    client_id: str
    question: str
    history: list[dict[str, str]]
    stream_mode: bool

    # Routing & parsed entities
    route: str
    intent: str
    order_no: str
    action_type: str
    matched_product_ids: list[int]
    list_all_products: bool

    # RAG / Guard intermediate state (kept JSON-serializable for SqliteSaver)
    top_score: float
    valid_policies_data: list[dict[str, Any]]
    expired_policies: list[dict[str, Any]]
    alternative_policies_data: list[dict[str, Any]]

    # Output fields
    answer: str
    citations: list[dict[str, Any]]
    approval_id: str | None
    approval_status: str | None
    unanswered_logged: bool
    used_llm: bool
    cache_hit: bool
    steps: list[dict[str, Any]]
    status: str
    pending_llm_stream: bool
