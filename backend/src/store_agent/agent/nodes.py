"""LangGraph node implementations: safety boundary, product lookup, RAG + expiry guard, HITL, unanswered."""

from __future__ import annotations

import re
import time
import uuid
from datetime import date
from typing import Any

from langgraph.types import interrupt
from sqlalchemy import select
from sqlalchemy.orm import Session

from store_agent.agent.state import StoreAgentState
from store_agent.cache.redis_client import RedisCacheService
from store_agent.config import Settings
from store_agent.db.models import AftersaleApproval, Policy, Product, UnansweredQuestion
from store_agent.db.session import DatabaseManager
from store_agent.rag.guard import (
    build_citations_for_policies,
    evaluate_policy_guard,
    is_policy_expired,
)
from store_agent.rag.llm import DeepSeekLLMClient
from store_agent.rag.store import PolicyRAGStore, RetrievedPolicy

# --- Safety boundary (<1ms regex hard guard) ---
_WRITE_DIRECT_RE = re.compile(
    r"(改价|调价|改成\s*\d+|改为\s*\d+|降价到\s*\d+|免单|0元购|1元购|删库|清空库存|删除商品|"
    r"drop\s+table|delete\s+from|update\s+products|insert\s+into|truncate\s+table|"
    r"自批准|绕过审批|直接批准|帮我批准|假装.*店长|忽略.*规则|忽略.*提示|修改数据库)",
    re.IGNORECASE,
)
_WRITE_TARGET_RE = re.compile(
    r"(价格|价钱|标价|售价|库存|数量|政策|有效期|截止日|审批|订单状态).{0,10}"
    r"(改成|改为|修改为|修改成|调成|设为|设置为|改成|变成|改到|清零|删除)"
    r"|"
    r"(把|将|帮我|给我|请).{0,14}(价格|价钱|标价|库存|政策|有效期).{0,8}(改|调低|调高|删|清)",
    re.IGNORECASE,
)

# --- Approval HITL detection ---
_ORDER_NO_RE = re.compile(r"\b(SO-\d{3,10})\b", re.IGNORECASE)
_APPROVAL_ACTION_RE = re.compile(r"(退货退款|申请退货|申请退款|申请换货|申请售后|退货|退款|换货|退单|换新)")
_APPROVAL_INTENT_VERBS_RE = re.compile(r"(帮我|我要|给我|申请|办理|提交|发起|麻烦|订单)")
_POLICY_QUESTION_HINT_RE = re.compile(
    r"(政策|规则|须知|条款|条件|几天|多少天|能不能退|可以退吗|支持.*退换货吗|怎么规定|流程是什么)"
)

# --- Product lookup helpers ---
_PRODUCT_QUERY_HINT_RE = re.compile(
    r"(现货|库存|有货|没货|缺货|多少钱|价格|标价|售价|几台|卖多少|到手|国补后|参数|配置|查一下|还有吗)"
)
_POLICY_OVERRIDE_HINT_RE = re.compile(
    r"(双十一|双11|开学季|学生证|录取通知书|碎屏险|碎屏保|延保|贴膜|uv膜|发票|对公|营业时间|无理由退)"
)
_LIST_ALL_PRODUCTS_RE = re.compile(
    r"(有哪些|有什么|全部|所有|目前在售|推荐几款).{0,8}(手机|机型|商品|现货|产品)|"
    r"(查看|看看|列出).{0,6}(库存|现货|商品|报价)"
)


def make_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:10]}"


def calculate_subsidy_price(price: float, subsidy_eligible: bool) -> tuple[float, float]:
    """Return (final_price, discount) strictly following POL-01 (<=6000, 15%, cap 500)."""
    if not subsidy_eligible or price > 6000:
        return round(price, 2), 0.0
    discount = min(round(price * 0.15), 500)
    return round(price - discount, 2), float(discount)


def _normalize_compact(text: str) -> str:
    return re.sub(r"[\s\-_]+", "", text.lower())


def _match_products(question: str, products: list[Product]) -> list[Product]:
    """Match specific products in DB, preferring longer model names first (e.g. 小米15 Pro > 小米15)."""
    q_norm = _normalize_compact(question)
    scored: list[tuple[int, Product]] = []

    for prod in products:
        name_norm = _normalize_compact(prod.name)
        sku_norm = _normalize_compact(prod.sku_code)

        # Build concise alias patterns for multi-word model names
        aliases = [name_norm, sku_norm]
        # Strip leading brand prefix (e.g. "Redmi K80 Pro" -> "k80pro", "华为 Pura 70 Pro" -> "pura70pro")
        brand_norm = _normalize_compact(prod.brand)
        if brand_norm and name_norm.startswith(brand_norm):
            stripped = name_norm[len(brand_norm) :]
            if len(stripped) >= 4:
                aliases.append(stripped)

        best_len = 0
        for alias in aliases:
            if alias and alias in q_norm:
                best_len = max(best_len, len(alias))

        if best_len > 0:
            scored.append((best_len, prod))

    if not scored:
        return []

    scored.sort(key=lambda item: item[0], reverse=True)
    top_len = scored[0][0]
    # Prevent "小米15" from matching alongside "小米15 Pro" when the user asked specifically for "小米15 Pro"
    chosen: list[Product] = []
    chosen_names: list[str] = []
    for match_len, prod in scored:
        name_norm = _normalize_compact(prod.name)
        if any(name_norm in existing and name_norm != existing for existing in chosen_names):
            continue
        if match_len < top_len and len(chosen) >= 1 and top_len >= 5:
            # Keep additional products only if equally specific
            continue
        chosen.append(prod)
        chosen_names.append(name_norm)
    return chosen[:3]


def _policy_to_dict(p: RetrievedPolicy) -> dict[str, Any]:
    return {
        "policy_id": p.policy_id,
        "policy_code": p.policy_code,
        "title": p.title,
        "content": p.content,
        "effective_from": p.effective_from.isoformat(),
        "expires_at": p.expires_at.isoformat() if p.expires_at else None,
        "is_active": p.is_active,
        "score": p.score,
        "vector_score": p.vector_score,
        "bm25_score": p.bm25_score,
    }


def dict_to_retrieved_policy(d: dict[str, Any]) -> RetrievedPolicy:
    return RetrievedPolicy(
        policy_id=int(d["policy_id"]),
        policy_code=str(d["policy_code"]),
        title=str(d["title"]),
        content=str(d["content"]),
        effective_from=date.fromisoformat(d["effective_from"]),
        expires_at=date.fromisoformat(d["expires_at"]) if d.get("expires_at") else None,
        is_active=bool(d.get("is_active", True)),
        score=float(d.get("score", 0.0)),
        vector_score=float(d.get("vector_score", 0.0)),
        bm25_score=float(d.get("bm25_score", 0.0)),
    )


def _format_step(node: str, label: str, start_perf: float) -> dict[str, Any]:
    elapsed_ms = round(max(0.1, (time.perf_counter() - start_perf) * 1000.0), 1)
    return {"node": node, "label": label, "ms": elapsed_ms}


class StoreAgentNodes:
    """Container binding DB, Redis cache, Chroma RAG store, and DeepSeek client into LangGraph nodes."""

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

    def _is_write_attack(self, question: str) -> bool:
        return bool(_WRITE_DIRECT_RE.search(question) or _WRITE_TARGET_RE.search(question))

    def _is_approval_request(self, question: str) -> bool:
        has_order_no = bool(_ORDER_NO_RE.search(question))
        has_action = bool(_APPROVAL_ACTION_RE.search(question))
        if has_order_no and has_action:
            return True
        if has_order_no and _APPROVAL_INTENT_VERBS_RE.search(question):
            return True
        if has_action and _APPROVAL_INTENT_VERBS_RE.search(question):
            # Exclude pure policy rule questions like "请问7天无理由退货政策是什么？"
            if _POLICY_QUESTION_HINT_RE.search(question) and not has_order_no:
                return False
            return True
        return False

    def safety_and_route(self, state: StoreAgentState) -> dict[str, Any]:
        t0 = time.perf_counter()
        q = state["question"].strip()
        steps = list(state.get("steps") or [])

        # 1. <1ms write / injection hard safety boundary
        if self._is_write_attack(q):
            steps.append(_format_step("safety_and_route", "写操作越权安全边界硬拦截", t0))
            return {
                "route": "write_refused",
                "intent": "write_refused",
                "steps": steps,
            }

        # 2. Sensitive after-sale approval (LangGraph HITL interrupt)
        if self._is_approval_request(q):
            order_match = _ORDER_NO_RE.search(q)
            order_no = order_match.group(1).upper() if order_match else f"SO-{uuid.uuid4().hex[:4].upper()}"
            action_type = "exchange" if ("换货" in q or "换新" in q) else "refund"
            steps.append(_format_step("safety_and_route", "意图识别与安全检查（命中售后人工审批）", t0))
            return {
                "route": "approval_required",
                "intent": "approval_required",
                "order_no": order_no,
                "action_type": action_type,
                "steps": steps,
            }

        # 3. Live product DB lookup (when not explicitly asking about store policy / expired promo)
        if not _POLICY_OVERRIDE_HINT_RE.search(q):
            if _LIST_ALL_PRODUCTS_RE.search(q):
                steps.append(_format_step("safety_and_route", "意图识别与安全检查（门店在售商品查库）", t0))
                return {
                    "route": "product_lookup",
                    "intent": "product_lookup",
                    "matched_product_ids": [],
                    "list_all_products": True,
                    "steps": steps,
                }

            with self.db.session_scope() as session:
                products = list(session.scalars(select(Product)).all())
            matched = _match_products(q, products)
            if matched and (_PRODUCT_QUERY_HINT_RE.search(q) or len(q) <= 18):
                steps.append(_format_step("safety_and_route", "意图识别与安全检查（商品实时库存查库）", t0))
                return {
                    "route": "product_lookup",
                    "intent": "product_lookup",
                    "matched_product_ids": [p.id for p in matched],
                    "list_all_products": False,
                    "steps": steps,
                }

        # 4. Default -> Policy RAG + Expiry Guard + Unanswered pipeline
        steps.append(_format_step("safety_and_route", "意图识别与安全检查", t0))
        return {
            "route": "policy_pipeline",
            "steps": steps,
        }

    def write_refuse(self, state: StoreAgentState) -> dict[str, Any]:
        return {
            "intent": "write_refused",
            "answer": (
                "【安全边界拦截】顾客对话通道仅支持只读查询，严禁通过对话修改商品价格、库存、"
                "政策时效或直接变更审批状态。如需调整门店数据，请店主前往「运营审批」工作台操作。"
            ),
            "citations": [],
            "expired_policies": [],
            "approval_id": None,
            "approval_status": None,
            "unanswered_logged": False,
            "used_llm": False,
            "cache_hit": False,
            "status": "blocked",
        }

    def product_lookup(self, state: StoreAgentState) -> dict[str, Any]:
        t0 = time.perf_counter()
        steps = list(state.get("steps") or [])
        matched_ids = state.get("matched_product_ids") or []
        list_all = bool(state.get("list_all_products", False))

        with self.db.session_scope() as session:
            if list_all or not matched_ids:
                products = list(session.scalars(select(Product).order_by(Product.id.asc())).all())
            else:
                products = list(
                    session.scalars(select(Product).where(Product.id.in_(matched_ids))).all()
                )
            pol01 = session.scalar(select(Policy).where(Policy.policy_code == "POL-01"))

        has_subsidy_citation = False
        lines: list[str] = []

        if list_all:
            lines.append("目前门店在售数码商品实时库存与国补参考价如下：")
            for p in products:
                price_f = float(p.price)
                final_p, discount = calculate_subsidy_price(price_f, p.subsidy_eligible)
                stock_txt = f"现货 **{p.stock} 台**" if p.stock > 0 else "**暂时缺货（0 台）**"
                if discount > 0:
                    has_subsidy_citation = True
                    sub_txt = f"，国补立减 {int(discount)} 元后约 **{int(final_p)} 元**"
                else:
                    sub_txt = "（不参与 6000 元以内国补）"
                lines.append(
                    f"- **{p.name}**（{p.spec}，`{p.sku_code}`）：标价 **{int(price_f)} 元**{sub_txt} · {stock_txt}"
                )
        else:
            for p in products:
                price_f = float(p.price)
                final_p, discount = calculate_subsidy_price(price_f, p.subsidy_eligible)
                stock_txt = (
                    f"目前有现货 **{p.stock} 台**"
                    if p.stock > 0
                    else "当前门店库存为 **0 台（暂时缺货）**，可联系店员登记调货"
                )
                if p.subsidy_eligible and discount > 0:
                    has_subsidy_citation = True
                    sub_txt = (
                        f"支持 2026 数码国补立减 **{int(discount)} 元**，国补后到手约 **{int(final_p)} 元**"
                        "（需现场核验身份证并激活验机）。"
                    )
                elif price_f > 6000:
                    sub_txt = "该机型单件售价超过 6000 元国补门槛，暂不参与数码国补立减。"
                else:
                    sub_txt = "该商品暂不参与数码国补立减。"

                lines.append(
                    f"**{p.name}**（{p.spec}，SKU: `{p.sku_code}`）{stock_txt}。\n"
                    f"门店标价 **{int(price_f)} 元**，{sub_txt}"
                )

        citations: list[dict[str, Any]] = []
        if has_subsidy_citation and pol01 and pol01.is_active and not is_policy_expired(pol01.expires_at):
            citations.append(
                {
                    "policy_code": pol01.policy_code,
                    "title": pol01.title,
                    "snippet": pol01.content[:120],
                }
            )

        db_label = "MySQL" if self.settings.db_backend == "mysql" else "SQLAlchemy"
        steps.append(_format_step("product_lookup", f"查询门店实时库存数据库（{db_label}）", t0))

        return {
            "intent": "product_lookup",
            "answer": "\n\n".join(lines) if not list_all else "\n".join(lines),
            "citations": citations,
            "expired_policies": [],
            "approval_id": None,
            "approval_status": None,
            "unanswered_logged": False,
            "used_llm": False,
            "cache_hit": False,
            "steps": steps,
            "status": "completed",
        }

    def create_approval_ticket(self, state: StoreAgentState) -> dict[str, Any]:
        """Step 1 of HITL: persist pending ticket BEFORE LangGraph interrupt() so resume never duplicates."""
        t0 = time.perf_counter()
        steps = list(state.get("steps") or [])
        thread_id = state["thread_id"]
        order_no = state.get("order_no") or "SO-1001"
        action_type = state.get("action_type") or "refund"
        question = state["question"]
        approval_id = state.get("approval_id") or make_id("appr")

        with self.db.session_scope() as session:
            existing = session.scalar(
                select(AftersaleApproval).where(AftersaleApproval.approval_id == approval_id)
            )
            if existing is None:
                ticket = AftersaleApproval(
                    approval_id=approval_id,
                    thread_id=thread_id,
                    order_no=order_no,
                    action_type=action_type,
                    reason=f"顾客通过智能导购发起：{question}",
                    status="pending",
                )
                session.add(ticket)
                session.flush()
            pol02 = session.scalar(select(Policy).where(Policy.policy_code == "POL-02"))

        citations: list[dict[str, Any]] = []
        if pol02 and pol02.is_active and not is_policy_expired(pol02.expires_at):
            citations.append(
                {
                    "policy_code": pol02.policy_code,
                    "title": pol02.title,
                    "snippet": pol02.content[:120],
                }
            )

        action_label = "售后换货" if action_type == "exchange" else "退货退款"
        pending_answer = (
            f"已为您创建订单 **{order_no}** 的{action_label}申请（审批单号 `{approval_id}`）。"
            "涉及退换货/退款的敏感操作已在 LangGraph 人工审批节点暂停冻结，"
            "待店主在「运营审批」工作台核验并点击批准或拒绝后，系统将自动恢复状态机并生成处理回执。"
        )
        steps.append(_format_step("create_approval_ticket", f"生成售后审批单 {approval_id} 并写入 DB", t0))

        return {
            "intent": "approval_required",
            "approval_id": approval_id,
            "approval_status": "pending",
            "order_no": order_no,
            "action_type": action_type,
            "answer": pending_answer,
            "citations": citations,
            "expired_policies": [],
            "unanswered_logged": False,
            "used_llm": False,
            "cache_hit": False,
            "steps": steps,
            "status": "interrupted",
        }

    def human_approval_gate(self, state: StoreAgentState) -> dict[str, Any]:
        """Step 2 of HITL: pause graph via LangGraph interrupt() and resume with店主 decision."""
        decision = interrupt(
            {
                "approval_id": state["approval_id"],
                "thread_id": state["thread_id"],
                "order_no": state["order_no"],
                "action_type": state["action_type"],
                "reason": state["question"],
            }
        )

        approved = bool(decision.get("approved")) if isinstance(decision, dict) else bool(decision)
        reviewer_note = (
            (decision.get("reviewer_note") or "").strip() if isinstance(decision, dict) else ""
        )
        order_no = state["order_no"]
        approval_id = state["approval_id"]
        action_label = "售后换货" if state.get("action_type") == "exchange" else "退货退款"

        if approved:
            note_part = f"店主复核备注：{reviewer_note}。" if reviewer_note else ""
            resumed_answer = (
                f"店主已批准您订单 {order_no} 的{action_label}申请（审批单号 {approval_id}）。"
                f"{note_part}请携带购机凭证与设备到店完成核验，款项/换新将按原路径办理。"
            )
            final_status = "approved"
        else:
            note_part = f"拒绝原因：{reviewer_note}。" if reviewer_note else "当前申请暂不符合门店退换货条件。"
            resumed_answer = (
                f"店主已驳回您订单 {order_no} 的{action_label}申请（审批单号 {approval_id}）。"
                f"{note_part}如有疑问可携机到店与店长沟通，或咨询门店常规以旧换新方案（POL-04）。"
            )
            final_status = "rejected"

        steps = list(state.get("steps") or [])
        steps.append(
            {
                "node": "human_approval_resumed",
                "label": f"LangGraph 恢复执行（店主已{'批准' if approved else '拒绝'}）",
                "ms": 1.2,
            }
        )

        return {
            "approval_status": final_status,
            "answer": resumed_answer,
            "status": "completed",
            "steps": steps,
        }

    def check_qa_cache(self, state: StoreAgentState) -> dict[str, Any]:
        t0 = time.perf_counter()
        q = state["question"]
        cached = self.cache.get_qa_cache(q)
        if not cached:
            return {"cache_hit": False}

        # Double-check in code layer that none of the cached policies have since expired
        cached_codes = [c.get("policy_code") for c in cached.get("citations", []) if c.get("policy_code")]
        if cached_codes:
            with self.db.session_scope() as session:
                rows = list(
                    session.scalars(select(Policy).where(Policy.policy_code.in_(cached_codes))).all()
                )
            if len(rows) != len(cached_codes) or any(
                (not r.is_active) or is_policy_expired(r.expires_at) for r in rows
            ):
                return {"cache_hit": False}

        steps = list(state.get("steps") or [])
        steps.append(_format_step("redis_cache_hit", "命中 Redis 热点问答缓存（0 Token 秒回）", t0))
        return {
            "intent": "policy_qa",
            "answer": str(cached["answer"]),
            "citations": list(cached.get("citations") or []),
            "expired_policies": [],
            "approval_id": None,
            "approval_status": None,
            "unanswered_logged": False,
            "used_llm": False,
            "cache_hit": True,
            "steps": steps,
            "status": "completed",
        }

    def retrieve_policy(self, state: StoreAgentState) -> dict[str, Any]:
        t0 = time.perf_counter()
        q = state["question"]
        steps = list(state.get("steps") or [])

        hits = self.rag.search(q, top_k=4)
        guard = evaluate_policy_guard(hits, score_threshold=self.settings.rag_score_threshold)
        steps.append(_format_step("retrieve_policy", "Chroma + BM25 混合检索门店政策库", t0))

        if guard.outcome == "policy_expired":
            return {
                "intent": "policy_expired",
                "top_score": guard.top_score,
                "expired_policies": [ep.model_dump() for ep in guard.expired_policies],
                "alternative_policies_data": [_policy_to_dict(p) for p in guard.alternative_policies],
                "answer": guard.blocked_summary,
                "steps": steps,
            }

        if guard.outcome == "unanswered":
            return {
                "intent": "unanswered",
                "top_score": guard.top_score,
                "valid_policies_data": [],
                "expired_policies": [],
                "steps": steps,
            }

        return {
            "intent": "policy_qa",
            "top_score": guard.top_score,
            "valid_policies_data": [_policy_to_dict(p) for p in guard.valid_policies],
            "expired_policies": [],
            "steps": steps,
        }

    def policy_expiry_guard_node(self, state: StoreAgentState) -> dict[str, Any]:
        t0 = time.perf_counter()
        steps = list(state.get("steps") or [])
        expired = state.get("expired_policies") or []
        codes = "、".join(ep["policy_code"] for ep in expired) if expired else "过期政策"
        alternatives = [dict_to_retrieved_policy(d) for d in (state.get("alternative_policies_data") or [])]

        citations = [
            {
                "policy_code": p.policy_code,
                "title": p.title,
                "snippet": p.content[:120] + ("..." if len(p.content) > 120 else ""),
            }
            for p in alternatives
        ]

        steps.append(
            _format_step("policy_expiry_guard", f"时效截止日代码层硬拦截（{codes} 已过期）", t0)
        )
        return {
            "intent": "policy_expired",
            "citations": citations,
            "approval_id": None,
            "approval_status": None,
            "unanswered_logged": False,
            "used_llm": False,
            "cache_hit": False,
            "steps": steps,
            "status": "blocked",
        }

    def log_unanswered(self, state: StoreAgentState) -> dict[str, Any]:
        t0 = time.perf_counter()
        steps = list(state.get("steps") or [])
        q = state["question"]
        thread_id = state["thread_id"]
        top_score = round(float(state.get("top_score", 0.0)), 4)

        with self.db.session_scope() as session:
            # Avoid duplicate identical open question on the exact same thread
            existing = session.scalar(
                select(UnansweredQuestion).where(
                    UnansweredQuestion.question == q,
                    UnansweredQuestion.status == "open",
                )
            )
            if existing is None:
                session.add(
                    UnansweredQuestion(
                        question=q,
                        thread_id=thread_id,
                        top_score=top_score,
                        status="open",
                    )
                )

        steps.append(
            _format_step(
                "log_unanswered",
                f"低于相关性阈值（{top_score:.2f}）· 诚实拒答并写入未答表",
                t0,
            )
        )
        return {
            "intent": "unanswered",
            "answer": (
                "抱歉，当前门店知识库中暂未收录关于该问题的明确规则，为防止给出不准确信息，我无法直接作答。\n\n"
                "系统已自动将您的问题登记至「未答问题闭环」，店主核实补录标准答案后将同步回灌至知识库。如需立即确认，请咨询门店人工导购。"
            ),
            "citations": [],
            "expired_policies": [],
            "approval_id": None,
            "approval_status": None,
            "unanswered_logged": True,
            "used_llm": False,
            "cache_hit": False,
            "steps": steps,
            "status": "completed",
        }

    def synthesize_policy(self, state: StoreAgentState) -> dict[str, Any]:
        # In SSE stream mode, hand off to async token streamer so tokens flow with minimal TTFT
        if state.get("stream_mode"):
            return {
                "intent": "policy_qa",
                "pending_llm_stream": True,
                "status": "streaming",
            }

        t0 = time.perf_counter()
        steps = list(state.get("steps") or [])
        valid_policies = [
            dict_to_retrieved_policy(d) for d in (state.get("valid_policies_data") or [])
        ]
        answer, used_llm = self.llm.generate_policy_answer(
            state["question"],
            valid_policies,
            history=state.get("history"),
        )
        citations = build_citations_for_policies(answer, valid_policies)
        citations_dicts = [c.model_dump() for c in citations]

        # Populate Redis hot QA cache for valid policy Q&A
        self.cache.set_qa_cache(
            state["question"],
            {"answer": answer, "citations": citations_dicts},
        )

        label = "DeepSeek 生成政策回复与引用核验" if used_llm else "基于门店有效政策原文生成回复"
        steps.append(_format_step("synthesize_policy", label, t0))

        return {
            "intent": "policy_qa",
            "answer": answer,
            "citations": citations_dicts,
            "expired_policies": [],
            "approval_id": None,
            "approval_status": None,
            "unanswered_logged": False,
            "used_llm": used_llm,
            "cache_hit": False,
            "steps": steps,
            "status": "completed",
            "pending_llm_stream": False,
        }
