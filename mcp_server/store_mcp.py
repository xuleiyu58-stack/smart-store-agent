"""Standalone standard MCP Server for Smart Store Agent (智店通).

Exposes 3 standard Model Context Protocol tools built directly on top of the
backend (`store_agent`) database, hybrid Chroma+BM25 RAG retriever, and
code-layer policy expiration guard:

1. `query_store_inventory`   — 查询门店商品实时库存、原价与国补后到手价
2. `search_store_policy`     — 检索门店政策并在代码层校验 `expires_at` 过期状态
3. `log_unanswered_question` — 登记库外未答问题至 `unanswered_questions` 闭环表

Usage:
    # Default stdio transport (for Claude Desktop / Cursor / Antigravity / MCP clients)
    python mcp_server/store_mcp.py

    # Optional SSE transport
    python mcp_server/store_mcp.py --transport sse --host 127.0.0.1 --port 8001
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from datetime import date
from pathlib import Path
from typing import Any

# Ensure backend/src is importable even when launched outside an editable install
_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_BACKEND_SRC = _PROJECT_ROOT / "backend" / "src"
if _BACKEND_SRC.exists() and str(_BACKEND_SRC) not in sys.path:
    sys.path.insert(0, str(_BACKEND_SRC))

# Configure logging strictly to stderr so stdout remains clean for stdio JSON-RPC framing
logging.basicConfig(
    level=logging.WARNING,
    stream=sys.stderr,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("smart_store_mcp")

from mcp.server.fastmcp import FastMCP  # noqa: E402
from sqlalchemy import select  # noqa: E402

from store_agent.agent.nodes import _match_products, calculate_subsidy_price  # noqa: E402
from store_agent.config import Settings, load_settings  # noqa: E402
from store_agent.db.models import Policy, Product, UnansweredQuestion  # noqa: E402
from store_agent.db.seed import seed_initial_data  # noqa: E402
from store_agent.db.session import DatabaseManager, format_dt, now_cn  # noqa: E402
from store_agent.rag.guard import evaluate_policy_guard, is_policy_expired  # noqa: E402
from store_agent.rag.store import PolicyRAGStore  # noqa: E402


class StoreMCPService:
    """Reusable service layer wrapping backend DB, hybrid RAG, and policy guard."""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        ephemeral_chroma: bool | None = None,
    ) -> None:
        self.settings = settings or load_settings()
        if ephemeral_chroma is None:
            # Default to in-process EphemeralClient for standalone MCP subprocesses so they
            # never contend with a concurrently running FastAPI PersistentClient lock.
            ephemeral_chroma = os.getenv("MCP_EPHEMERAL_CHROMA", "true").lower() not in {
                "0",
                "false",
                "no",
            }
        self._ephemeral_chroma = ephemeral_chroma
        self.db = DatabaseManager(self.settings.database_url)
        self.db.create_all()
        self.rag = PolicyRAGStore(
            persist_dir=None if ephemeral_chroma else self.settings.chroma_persist_dir,
            ephemeral=ephemeral_chroma,
        )
        self._policy_signature: tuple[tuple[int, str, str | None, bool, int], ...] = ()
        with self.db.session_scope() as session:
            seed_initial_data(session)
            self._sync_rag_index(session, force=True)

    def _compute_policy_signature(
        self, policies: list[Policy]
    ) -> tuple[tuple[int, str, str | None, bool, int], ...]:
        return tuple(
            (
                p.id,
                p.policy_code,
                p.expires_at.isoformat() if p.expires_at else None,
                bool(p.is_active),
                len(p.content),
            )
            for p in policies
        )

    def _sync_rag_index(self, session, *, force: bool = False) -> None:
        rows = list(session.scalars(select(Policy).order_by(Policy.id.asc())).all())
        sig = self._compute_policy_signature(rows)
        if force or sig != self._policy_signature:
            self.rag.rebuild_from_policies(rows)
            self._policy_signature = sig

    def query_store_inventory(
        self,
        query: str = "",
        include_out_of_stock: bool = True,
    ) -> dict[str, Any]:
        """查询门店商品实时库存、标价与 2026 数码国补后到手价。"""
        cleaned = (query or "").strip()
        with self.db.session_scope() as session:
            all_products = list(session.scalars(select(Product).order_by(Product.id.asc())).all())

        if not cleaned or cleaned in {"*", "全部", "所有", "all", "ALL"}:
            matched = all_products
        else:
            matched = _match_products(cleaned, all_products)
            if not matched:
                q_lower = cleaned.lower()
                matched = [
                    p
                    for p in all_products
                    if (
                        q_lower in p.name.lower()
                        or q_lower in p.brand.lower()
                        or q_lower in p.sku_code.lower()
                        or q_lower in p.spec.lower()
                    )
                ]

        if not include_out_of_stock:
            matched = [p for p in matched if int(p.stock) > 0]

        items: list[dict[str, Any]] = []
        for p in matched:
            price_f = float(p.price)
            final_price, discount = calculate_subsidy_price(price_f, bool(p.subsidy_eligible))
            items.append(
                {
                    "id": p.id,
                    "sku_code": p.sku_code,
                    "name": p.name,
                    "brand": p.brand,
                    "spec": p.spec,
                    "price": price_f,
                    "subsidy_eligible": bool(p.subsidy_eligible),
                    "subsidy_discount": discount,
                    "final_price": final_price,
                    "stock": int(p.stock),
                    "in_stock": int(p.stock) > 0,
                    "updated_at": format_dt(p.updated_at),
                }
            )

        if not items:
            summary = f"未在门店商品库中匹配到「{cleaned}」相关商品。"
        elif len(items) == 1:
            one = items[0]
            stock_desc = f"现货 {one['stock']} 台" if one["in_stock"] else "暂时缺货（0 台）"
            sub_desc = (
                f"支持国补立减 {int(one['subsidy_discount'])} 元，到手约 {int(one['final_price'])} 元"
                if one["subsidy_discount"] > 0
                else "暂不参与 6000 元以内数码国补"
            )
            summary = f"{one['name']}（{one['spec']}）标价 {int(one['price'])} 元，{sub_desc}，{stock_desc}。"
        else:
            summary = f"共匹配到 {len(items)} 款门店商品（数据源：{self.settings.db_backend}）。"

        return {
            "query": cleaned,
            "db_backend": self.settings.db_backend,
            "matched_count": len(items),
            "items": items,
            "summary": summary,
        }

    def search_store_policy(
        self,
        query: str,
        top_k: int = 4,
        as_of_date: str | None = None,
    ) -> dict[str, Any]:
        """检索门店政策知识库并在代码层校验 `expires_at` 过期状态。"""
        cleaned = (query or "").strip()
        if not cleaned:
            return {
                "error": "查询内容 query 不能为空",
                "outcome": "unanswered",
                "is_expired_blocked": False,
                "top_score": 0.0,
                "score_threshold": self.settings.rag_score_threshold,
                "valid_policies": [],
                "expired_policies": [],
                "alternative_policies": [],
                "blocked_summary": "",
            }

        ref_day: date | None = None
        if as_of_date:
            try:
                ref_day = date.fromisoformat(as_of_date.strip())
            except ValueError:
                return {
                    "error": f"as_of_date 格式非法（应为 YYYY-MM-DD）：{as_of_date}",
                    "outcome": "unanswered",
                    "is_expired_blocked": False,
                    "top_score": 0.0,
                    "score_threshold": self.settings.rag_score_threshold,
                    "valid_policies": [],
                    "expired_policies": [],
                    "alternative_policies": [],
                    "blocked_summary": "",
                }
        else:
            ref_day = now_cn().date()

        clamped_k = max(1, min(int(top_k), 10))
        with self.db.session_scope() as session:
            self._sync_rag_index(session)

        hits = self.rag.search(cleaned, top_k=clamped_k)
        guard = evaluate_policy_guard(
            hits,
            score_threshold=self.settings.rag_score_threshold,
            today=ref_day,
        )

        valid_list = [
            {
                "policy_code": p.policy_code,
                "title": p.title,
                "content": p.content,
                "effective_from": p.effective_from.isoformat(),
                "expires_at": p.expires_at.isoformat() if p.expires_at else None,
                "is_expired": is_policy_expired(p.expires_at, ref_day),
                "score": p.score,
                "vector_score": p.vector_score,
                "bm25_score": p.bm25_score,
            }
            for p in guard.valid_policies
        ]

        expired_list = [
            {
                "policy_code": ep.policy_code,
                "title": ep.title,
                "expires_at": ep.expires_at,
                "is_expired": True,
            }
            for ep in guard.expired_policies
        ]

        alt_list = [
            {
                "policy_code": p.policy_code,
                "title": p.title,
                "content": p.content,
                "effective_from": p.effective_from.isoformat(),
                "expires_at": p.expires_at.isoformat() if p.expires_at else None,
                "is_expired": False,
                "score": p.score,
            }
            for p in guard.alternative_policies
        ]

        return {
            "query": cleaned,
            "as_of_date": ref_day.isoformat(),
            "outcome": guard.outcome,
            "is_expired_blocked": guard.outcome == "policy_expired",
            "top_score": round(float(guard.top_score), 4),
            "score_threshold": self.settings.rag_score_threshold,
            "valid_policies": valid_list,
            "expired_policies": expired_list,
            "alternative_policies": alt_list,
            "blocked_summary": guard.blocked_summary,
        }

    def log_unanswered_question(
        self,
        question: str,
        thread_id: str = "mcp-client",
        top_score: float | None = None,
    ) -> dict[str, Any]:
        """将知识库外无法回答的顾客问题登记至 `unanswered_questions` 闭环表。"""
        cleaned_q = (question or "").strip()
        if not cleaned_q:
            return {
                "error": "问题内容 question 不能为空",
                "created": False,
            }

        cleaned_tid = (thread_id or "mcp-client").strip()[:64] or "mcp-client"
        score_val = round(float(top_score), 4) if top_score is not None else None

        with self.db.session_scope() as session:
            existing = session.scalar(
                select(UnansweredQuestion).where(
                    UnansweredQuestion.question == cleaned_q,
                    UnansweredQuestion.status == "open",
                )
            )
            if existing is not None:
                return {
                    "id": existing.id,
                    "question": existing.question,
                    "thread_id": existing.thread_id,
                    "top_score": existing.top_score,
                    "status": existing.status,
                    "created": False,
                    "created_at": format_dt(existing.created_at) or "",
                    "message": f"该未答问题已在闭环队列中（ID #{existing.id}），无需重复登记。",
                }

            record = UnansweredQuestion(
                question=cleaned_q,
                thread_id=cleaned_tid,
                top_score=score_val,
                status="open",
            )
            session.add(record)
            session.flush()
            session.refresh(record)
            return {
                "id": record.id,
                "question": record.question,
                "thread_id": record.thread_id,
                "top_score": record.top_score,
                "status": record.status,
                "created": True,
                "created_at": format_dt(record.created_at) or "",
                "message": (
                    f"已成功登记库外未答问题（ID #{record.id}），店主可在 /admin 运营台补录标准答案并回灌知识库。"
                ),
            }

    def close(self) -> None:
        self.db.dispose()


def create_mcp_server(
    service: StoreMCPService | None = None,
    *,
    host: str = "127.0.0.1",
    port: int = 8001,
) -> FastMCP:
    """Create and configure the FastMCP server with the 3 standard Smart Store tools."""
    _service_holder: dict[str, StoreMCPService] = {}
    if service is not None:
        _service_holder["svc"] = service

    def _get_service() -> StoreMCPService:
        if "svc" not in _service_holder:
            _service_holder["svc"] = StoreMCPService()
        return _service_holder["svc"]

    mcp = FastMCP(
        name="smart-store-agent-mcp",
        instructions=(
            "智店通（Smart Store Agent）线下数码零售门店标准 MCP Server，"
            "提供商品库存与国补价实时查库、门店政策检索与时效过期硬校验、库外未答问题闭环登记能力。"
        ),
        host=host,
        port=port,
        log_level="WARNING",
    )

    @mcp.tool()
    def query_store_inventory(
        query: str = "",
        include_out_of_stock: bool = True,
    ) -> dict[str, Any]:
        """查询门店商品实时库存、原价与 2026 数码国补到手价（复用 backend 商品表与 POL-01 国补公式）。

        Args:
            query: 商品型号、品牌或 SKU 关键词（如 '小米15 Pro'、'iPhone 16 Pro'、'XM15P-512'）；留空或传 '全部' 返回门店全部商品。
            include_out_of_stock: 是否包含库存为 0 的缺货商品，默认 True。
        """
        return _get_service().query_store_inventory(
            query=query,
            include_out_of_stock=include_out_of_stock,
        )

    @mcp.tool()
    def search_store_policy(
        query: str,
        top_k: int = 4,
        as_of_date: str | None = None,
    ) -> dict[str, Any]:
        """检索门店政策知识库并在代码层校验 expires_at 时效过期状态（过期政策直接拦截标记）。

        Args:
            query: 顾客咨询的政策或活动问题（如 '国补手机最高立减多少'、'双十一以旧换新补贴还能领吗'）。
            top_k: 混合检索候选数（1~10），默认 4。
            as_of_date: 可选基准日期 YYYY-MM-DD（默认按当前 UTC+8 日期校验时效）。
        """
        return _get_service().search_store_policy(
            query=query,
            top_k=top_k,
            as_of_date=as_of_date,
        )

    @mcp.tool()
    def log_unanswered_question(
        question: str,
        thread_id: str = "mcp-client",
        top_score: float | None = None,
    ) -> dict[str, Any]:
        """登记知识库外无法回答的问题至 unanswered_questions 闭环表（内置防重复去重），供店主在 /admin 补录回灌。

        Args:
            question: 顾客原始提问内容。
            thread_id: 会话线程标识，默认 'mcp-client'。
            top_score: 检索最高相关性得分（可选）。
        """
        return _get_service().log_unanswered_question(
            question=question,
            thread_id=thread_id,
            top_score=top_score,
        )

    return mcp


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Smart Store Agent (智店通) standalone MCP Server (stdio / sse)."
    )
    parser.add_argument(
        "--transport",
        choices=["stdio", "sse", "streamable-http"],
        default=os.getenv("MCP_TRANSPORT", "stdio"),
        help="MCP transport protocol (default: stdio).",
    )
    parser.add_argument(
        "--host",
        default=os.getenv("MCP_HOST", "127.0.0.1"),
        help="Bind host for sse / streamable-http transport (default: 127.0.0.1).",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.getenv("MCP_PORT", "8001")),
        help="Bind port for sse / streamable-http transport (default: 8001).",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    # Eagerly initialize DB + RAG before accepting MCP client requests
    service = StoreMCPService()
    server = create_mcp_server(service=service, host=args.host, port=args.port)
    try:
        server.run(transport=args.transport)
    finally:
        service.close()


if __name__ == "__main__":
    main()
