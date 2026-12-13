"""Compiled LangGraph StateGraph with SqliteSaver checkpointer, sync/SSE runners, and HITL resume."""

from __future__ import annotations

import asyncio
import json
import sqlite3
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command

from store_agent.agent.nodes import (
    StoreAgentNodes,
    dict_to_retrieved_policy,
    make_id,
)
from store_agent.agent.state import StoreAgentState
from store_agent.cache.redis_client import RedisCacheService
from store_agent.config import Settings
from store_agent.db.models import AgentRun
from store_agent.db.session import DatabaseManager
from store_agent.rag.guard import build_citations_for_policies
from store_agent.rag.llm import DeepSeekLLMClient
from store_agent.rag.store import PolicyRAGStore
from store_agent.schemas import (
    ChatRequest,
    ChatResponse,
    ExecutionStep,
    ExpiredPolicyNotice,
    PolicyCitation,
)


def _route_after_safety(state: StoreAgentState) -> str:
    route = state.get("route", "policy_pipeline")
    if route == "write_refused":
        return "write_refuse"
    if route == "approval_required":
        return "create_approval_ticket"
    if route == "product_lookup":
        return "product_lookup"
    return "check_qa_cache"


def _route_after_cache(state: StoreAgentState) -> str:
    return END if state.get("cache_hit") else "retrieve_policy"


def _route_after_retrieve(state: StoreAgentState) -> str:
    intent = state.get("intent")
    if intent == "policy_expired":
        return "policy_expiry_guard"
    if intent == "unanswered":
        return "log_unanswered"
    return "synthesize_policy"


def _sse_event(event_name: str, payload: dict[str, Any]) -> str:
    return f"event: {event_name}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


class StoreAgentRunner:
    """Lifecycle-managed LangGraph workflow runner with SqliteSaver HITL persistence."""

    def __init__(
        self,
        *,
        settings: Settings,
        db: DatabaseManager,
        cache: RedisCacheService,
        rag: PolicyRAGStore,
        llm: DeepSeekLLMClient,
    ) -> None:
        self.settings = settings
        self.db = db
        self.cache = cache
        self.rag = rag
        self.llm = llm
        self.nodes = StoreAgentNodes(
            settings=settings,
            db=db,
            cache=cache,
            rag=rag,
            llm=llm,
        )

        checkpoint_path: Path = settings.checkpoint_db_path
        checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
        self._checkpoint_conn = sqlite3.connect(
            str(checkpoint_path),
            check_same_thread=False,
        )
        self._checkpointer = SqliteSaver(self._checkpoint_conn)
        self._checkpointer.setup()
        self.graph = self._compile_graph()

    def _compile_graph(self):
        builder = StateGraph(StoreAgentState)
        builder.add_node("safety_and_route", self.nodes.safety_and_route)
        builder.add_node("write_refuse", self.nodes.write_refuse)
        builder.add_node("product_lookup", self.nodes.product_lookup)
        builder.add_node("create_approval_ticket", self.nodes.create_approval_ticket)
        builder.add_node("human_approval_gate", self.nodes.human_approval_gate)
        builder.add_node("check_qa_cache", self.nodes.check_qa_cache)
        builder.add_node("retrieve_policy", self.nodes.retrieve_policy)
        builder.add_node("policy_expiry_guard", self.nodes.policy_expiry_guard_node)
        builder.add_node("log_unanswered", self.nodes.log_unanswered)
        builder.add_node("synthesize_policy", self.nodes.synthesize_policy)

        builder.add_edge(START, "safety_and_route")
        builder.add_conditional_edges(
            "safety_and_route",
            _route_after_safety,
            {
                "write_refuse": "write_refuse",
                "create_approval_ticket": "create_approval_ticket",
                "product_lookup": "product_lookup",
                "check_qa_cache": "check_qa_cache",
            },
        )
        builder.add_edge("write_refuse", END)
        builder.add_edge("product_lookup", END)
        builder.add_edge("create_approval_ticket", "human_approval_gate")
        builder.add_edge("human_approval_gate", END)

        builder.add_conditional_edges(
            "check_qa_cache",
            _route_after_cache,
            {
                END: END,
                "retrieve_policy": "retrieve_policy",
            },
        )
        builder.add_conditional_edges(
            "retrieve_policy",
            _route_after_retrieve,
            {
                "policy_expiry_guard": "policy_expiry_guard",
                "log_unanswered": "log_unanswered",
                "synthesize_policy": "synthesize_policy",
            },
        )
        builder.add_edge("policy_expiry_guard", END)
        builder.add_edge("log_unanswered", END)
        builder.add_edge("synthesize_policy", END)

        return builder.compile(checkpointer=self._checkpointer)

    @staticmethod
    def hitl_checkpoint_thread_id(thread_id: str, approval_id: str) -> str:
        return f"hitl:{thread_id}:{approval_id}"

    def _record_agent_run(
        self,
        *,
        response: ChatResponse,
        question: str,
        status: str,
    ) -> None:
        with self.db.session_scope() as session:
            session.add(
                AgentRun(
                    run_id=response.run_id,
                    trace_id=response.trace_id,
                    thread_id=response.thread_id,
                    question=question,
                    intent=response.intent,
                    used_llm=response.used_llm,
                    cache_hit=response.cache_hit,
                    latency_ms=response.latency_ms,
                    node_timings_json=json.dumps(
                        [s.model_dump() for s in response.steps],
                        ensure_ascii=False,
                    ),
                    status=status,
                )
            )

    def _build_chat_response(
        self,
        state: dict[str, Any],
        *,
        run_id: str,
        trace_id: str,
        thread_id: str,
        total_latency_ms: float,
    ) -> ChatResponse:
        steps = [ExecutionStep(**s) for s in (state.get("steps") or [])]
        citations = [PolicyCitation(**c) for c in (state.get("citations") or [])]
        expired = [ExpiredPolicyNotice(**e) for e in (state.get("expired_policies") or [])]

        return ChatResponse(
            run_id=run_id,
            trace_id=trace_id,
            thread_id=thread_id,
            intent=state["intent"],
            answer=state.get("answer", ""),
            citations=citations,
            expired_policies=expired,
            approval_id=state.get("approval_id"),
            approval_status=state.get("approval_status"),
            unanswered_logged=bool(state.get("unanswered_logged", False)),
            used_llm=bool(state.get("used_llm", False)),
            cache_hit=bool(state.get("cache_hit", False)),
            latency_ms=round(total_latency_ms, 1),
            steps=steps,
        )

    def run_chat(self, req: ChatRequest) -> ChatResponse:
        """Execute full LangGraph workflow synchronously for POST /api/v1/chat."""
        start_t = time.perf_counter()
        run_id = make_id("run")
        trace_id = make_id("tr")
        thread_id = req.thread_id or make_id("th")
        pre_approval_id = make_id("appr")
        history = self.cache.get_memory(thread_id)

        # Scope checkpoint thread cleanly so concurrent/subsequent turns never clobber HITL state
        is_hitl_candidate = self.nodes._is_approval_request(req.question) and not self.nodes._is_write_attack(req.question)
        checkpoint_tid = (
            self.hitl_checkpoint_thread_id(thread_id, pre_approval_id)
            if is_hitl_candidate
            else f"turn:{thread_id}:{run_id}"
        )

        initial_state: StoreAgentState = {
            "run_id": run_id,
            "trace_id": trace_id,
            "thread_id": thread_id,
            "client_id": req.client_id,
            "question": req.question,
            "history": history,
            "stream_mode": False,
            "steps": [],
            **({"approval_id": pre_approval_id} if is_hitl_candidate else {}),
        }

        result: dict[str, Any] = self.graph.invoke(
            initial_state,
            config={"configurable": {"thread_id": checkpoint_tid}},
        )

        if "__interrupt__" in result:
            steps = list(result.get("steps") or [])
            steps.append(
                {
                    "node": "langgraph_interrupt",
                    "label": "LangGraph interrupt() 暂停冻结等待店主审批",
                    "ms": 1.8,
                }
            )
            result["steps"] = steps
            result["status"] = "interrupted"

        total_ms = max(0.1, (time.perf_counter() - start_t) * 1000.0)
        response = self._build_chat_response(
            result,
            run_id=run_id,
            trace_id=trace_id,
            thread_id=thread_id,
            total_latency_ms=total_ms,
        )

        self.cache.append_memory(thread_id, req.question, response.answer)
        self._record_agent_run(
            response=response,
            question=req.question,
            status=str(result.get("status") or "completed"),
        )
        return response

    async def stream_chat(self, req: ChatRequest) -> AsyncIterator[str]:
        """Execute LangGraph workflow and stream SSE events (node -> token -> done)."""
        start_t = time.perf_counter()
        run_id = make_id("run")
        trace_id = make_id("tr")
        thread_id = req.thread_id or make_id("th")
        pre_approval_id = make_id("appr")
        history = self.cache.get_memory(thread_id)

        is_hitl_candidate = self.nodes._is_approval_request(req.question) and not self.nodes._is_write_attack(req.question)
        checkpoint_tid = (
            self.hitl_checkpoint_thread_id(thread_id, pre_approval_id)
            if is_hitl_candidate
            else f"turn:{thread_id}:{run_id}"
        )

        initial_state: StoreAgentState = {
            "run_id": run_id,
            "trace_id": trace_id,
            "thread_id": thread_id,
            "client_id": req.client_id,
            "question": req.question,
            "history": history,
            "stream_mode": True,
            "steps": [],
            **({"approval_id": pre_approval_id} if is_hitl_candidate else {}),
        }

        result: dict[str, Any] = await asyncio.to_thread(
            self.graph.invoke,
            initial_state,
            {"configurable": {"thread_id": checkpoint_tid}},
        )

        if "__interrupt__" in result:
            steps = list(result.get("steps") or [])
            steps.append(
                {
                    "node": "langgraph_interrupt",
                    "label": "LangGraph interrupt() 暂停冻结等待店主审批",
                    "ms": 1.8,
                }
            )
            result["steps"] = steps
            result["status"] = "interrupted"

        # 1. Emit completed graph node steps
        for step in result.get("steps") or []:
            yield _sse_event("node", step)

        # 2. Stream tokens — genuine DeepSeek SSE streaming for policy_qa cache misses
        if result.get("pending_llm_stream"):
            valid_policies = [
                dict_to_retrieved_policy(d) for d in (result.get("valid_policies_data") or [])
            ]
            t_llm = time.perf_counter()
            chunks: list[str] = []
            used_llm = False

            async for delta, chunk_used_llm in self.llm.stream_policy_answer(
                req.question,
                valid_policies,
                history=history,
            ):
                if chunk_used_llm:
                    used_llm = True
                chunks.append(delta)
                yield _sse_event("token", {"delta": delta})

            full_answer = "".join(chunks).strip()
            citations = build_citations_for_policies(full_answer, valid_policies)
            citations_dicts = [c.model_dump() for c in citations]

            self.cache.set_qa_cache(
                req.question,
                {"answer": full_answer, "citations": citations_dicts},
            )

            llm_ms = round(max(0.1, (time.perf_counter() - t_llm) * 1000.0), 1)
            llm_step = {
                "node": "synthesize_policy",
                "label": "DeepSeek 流式生成与引用核验" if used_llm else "基于门店有效政策原文生成回复",
                "ms": llm_ms,
            }
            yield _sse_event("node", llm_step)

            steps_all = list(result.get("steps") or []) + [llm_step]
            result.update(
                {
                    "answer": full_answer,
                    "citations": citations_dicts,
                    "used_llm": used_llm,
                    "cache_hit": False,
                    "steps": steps_all,
                    "status": "completed",
                }
            )
        else:
            # Smoothly stream deterministic / cached / blocked answers for crisp UX
            answer_text = str(result.get("answer") or "")
            chunk_size = 10
            for idx in range(0, len(answer_text), chunk_size):
                yield _sse_event("token", {"delta": answer_text[idx : idx + chunk_size]})
                await asyncio.sleep(0.008)

        total_ms = max(0.1, (time.perf_counter() - start_t) * 1000.0)
        response = self._build_chat_response(
            result,
            run_id=run_id,
            trace_id=trace_id,
            thread_id=thread_id,
            total_latency_ms=total_ms,
        )

        self.cache.append_memory(thread_id, req.question, response.answer)
        self._record_agent_run(
            response=response,
            question=req.question,
            status=str(result.get("status") or "completed"),
        )

        yield _sse_event("done", response.model_dump())

    def resume_approval(
        self,
        *,
        thread_id: str,
        approval_id: str,
        order_no: str,
        action_type: str,
        approved: bool,
        reviewer_note: str | None,
    ) -> str:
        """Resume paused LangGraph HITL checkpoint via Command(resume=...)."""
        checkpoint_tid = self.hitl_checkpoint_thread_id(thread_id, approval_id)
        config = {"configurable": {"thread_id": checkpoint_tid}}
        snapshot = self.graph.get_state(config)

        if snapshot and snapshot.next:
            resumed: dict[str, Any] = self.graph.invoke(
                Command(
                    resume={
                        "approved": approved,
                        "reviewer_note": reviewer_note or "",
                    }
                ),
                config=config,
            )
            resumed_answer = str(resumed.get("answer") or "").strip()
        else:
            # Graceful fallback if checkpoint DB was reset while SQL DB retained a pending row
            action_label = "售后换货" if action_type == "exchange" else "退货退款"
            note = (reviewer_note or "").strip()
            if approved:
                note_part = f"店主复核备注：{note}。" if note else ""
                resumed_answer = (
                    f"店主已批准您订单 {order_no} 的{action_label}申请（审批单号 {approval_id}）。"
                    f"{note_part}请携带购机凭证与设备到店完成核验。"
                )
            else:
                note_part = f"拒绝原因：{note}。" if note else "当前申请暂不符合门店退换货条件。"
                resumed_answer = (
                    f"店主已驳回您订单 {order_no} 的{action_label}申请（审批单号 {approval_id}）。"
                    f"{note_part}"
                )

        # Append resumed receipt into short-term dialogue memory
        self.cache.append_memory(
            thread_id,
            f"[店主审批通知] 订单 {order_no} ({approval_id}) 已{'批准' if approved else '拒绝'}",
            resumed_answer,
        )
        return resumed_answer

    def close(self) -> None:
        try:
            self._checkpoint_conn.close()
        except Exception:
            pass
