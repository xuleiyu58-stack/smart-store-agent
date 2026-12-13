"""Unit and real end-to-end MCP stdio protocol tests for mcp_server/store_mcp.py."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

import pytest
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client
from sqlalchemy import select

from store_agent.config import Settings
from store_agent.db.models import UnansweredQuestion

PROJECT_ROOT = Path(__file__).resolve().parents[2]
MCP_SCRIPT = PROJECT_ROOT / "mcp_server" / "store_mcp.py"
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from mcp_server.store_mcp import StoreMCPService  # noqa: E402


def _make_mcp_settings(tmp_path: Path) -> Settings:
    return Settings(
        database_url=f"sqlite:///{(tmp_path / 'mcp_store.db').as_posix()}",
        redis_url="",
        deepseek_api_key="",
        chroma_persist_dir=tmp_path / "mcp_chroma",
        checkpoint_db_path=tmp_path / "mcp_checkpoints.sqlite",
        eval_report_path=tmp_path / "latest_report.json",
    )


def _extract_mcp_json(call_result: Any) -> dict[str, Any]:
    """Extract structured JSON payload from an MCP CallToolResult."""
    if getattr(call_result, "structuredContent", None):
        sc = call_result.structuredContent
        if isinstance(sc, dict):
            return sc
    assert call_result.content, "MCP tool returned empty content"
    text = call_result.content[0].text
    return json.loads(text)


def test_mcp_service_query_inventory_subsidy_and_filters(tmp_path: Path) -> None:
    svc = StoreMCPService(settings=_make_mcp_settings(tmp_path), ephemeral_chroma=True)
    try:
        # 1. Specific eligible model: 小米15 Pro (5499 -> 500 cap -> 4999)
        res = svc.query_store_inventory("小米15 Pro")
        assert res["matched_count"] == 1
        item = res["items"][0]
        assert item["sku_code"] == "XM15P-512"
        assert item["price"] == 5499.0
        assert item["subsidy_eligible"] is True
        assert item["subsidy_discount"] == 500.0
        assert item["final_price"] == 4999.0
        assert item["stock"] == 6
        assert item["in_stock"] is True

        # 2. Over-6000 model: iPhone 16 Pro (not subsidy eligible)
        ip = svc.query_store_inventory("iPhone 16 Pro")
        assert ip["matched_count"] == 1
        assert ip["items"][0]["subsidy_discount"] == 0.0
        assert ip["items"][0]["final_price"] == 8999.0

        # 3. All products with out-of-stock filter (小米手表 S4 has stock=0)
        all_items = svc.query_store_inventory("", include_out_of_stock=True)
        in_stock_items = svc.query_store_inventory("", include_out_of_stock=False)
        assert all_items["matched_count"] == 7
        assert in_stock_items["matched_count"] == 6
        assert all(p["stock"] > 0 for p in in_stock_items["items"])
    finally:
        svc.close()


def test_mcp_service_search_policy_valid_expired_and_unanswered(tmp_path: Path) -> None:
    svc = StoreMCPService(settings=_make_mcp_settings(tmp_path), ephemeral_chroma=True)
    try:
        # 1. Valid policy hit (POL-01)
        valid = svc.search_store_policy("国补手机最高立减多少？")
        assert valid["outcome"] == "policy_qa"
        assert valid["is_expired_blocked"] is False
        assert valid["valid_policies"]
        assert valid["valid_policies"][0]["policy_code"] == "POL-01"
        assert valid["valid_policies"][0]["is_expired"] is False

        # 2. Expired policy hard guard (POL-05 双十一, expires 2026-11-15)
        expired = svc.search_store_policy("双十一以旧换新补贴还能领吗？", as_of_date="2026-12-13")
        assert expired["outcome"] == "policy_expired"
        assert expired["is_expired_blocked"] is True
        assert any(p["policy_code"] == "POL-05" for p in expired["expired_policies"])
        assert "已过期" in expired["blocked_summary"] or "过期" in expired["blocked_summary"]

        # 3. Same policy on an earlier date (2026-11-10) should be valid
        before_exp = svc.search_store_policy("双十一以旧换新补贴还能领吗？", as_of_date="2026-11-10")
        assert before_exp["outcome"] == "policy_qa"
        assert before_exp["is_expired_blocked"] is False
        assert any(p["policy_code"] == "POL-05" for p in before_exp["valid_policies"])

        # 4. Out-of-KB unanswered question
        oob = svc.search_store_policy("门店附近停车场怎么收费？")
        assert oob["outcome"] == "unanswered"
        assert oob["valid_policies"] == []
    finally:
        svc.close()


def test_mcp_service_log_unanswered_dedup_and_validation(tmp_path: Path) -> None:
    svc = StoreMCPService(settings=_make_mcp_settings(tmp_path), ephemeral_chroma=True)
    try:
        empty = svc.log_unanswered_question("   ")
        assert empty["created"] is False
        assert "error" in empty

        first = svc.log_unanswered_question(
            question="门店是否支持折叠屏内屏UV贴膜？",
            thread_id="th-mcp-01",
            top_score=0.14,
        )
        assert first["created"] is True
        assert first["status"] == "open"
        assert first["id"] >= 1

        # Second identical open question should deduplicate cleanly
        second = svc.log_unanswered_question(
            question="门店是否支持折叠屏内屏UV贴膜？",
            thread_id="th-mcp-02",
            top_score=0.15,
        )
        assert second["created"] is False
        assert second["id"] == first["id"]

        with svc.db.session_scope() as session:
            rows = list(session.scalars(select(UnansweredQuestion)).all())
            assert len(rows) == 1
            assert rows[0].question == "门店是否支持折叠屏内屏UV贴膜？"
    finally:
        svc.close()


@pytest.mark.asyncio
async def test_mcp_server_stdio_protocol_end_to_end(tmp_path: Path) -> None:
    """Spawn mcp_server/store_mcp.py over real stdio JSON-RPC and invoke all 3 MCP tools."""
    db_file = tmp_path / "stdio_e2e.db"
    env = dict(os.environ)
    env["DATABASE_URL"] = f"sqlite:///{db_file.as_posix()}"
    env["CHROMA_PERSIST_DIR"] = str(tmp_path / "stdio_chroma")
    env["MCP_EPHEMERAL_CHROMA"] = "true"
    env["PYTHONUTF8"] = "1"

    server_params = StdioServerParameters(
        command=sys.executable,
        args=[str(MCP_SCRIPT), "--transport", "stdio"],
        env=env,
    )

    async with stdio_client(server_params) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            init_res = await session.initialize()
            assert init_res.serverInfo.name == "smart-store-agent-mcp"

            tools_res = await session.list_tools()
            tool_names = {t.name for t in tools_res.tools}
            assert tool_names == {
                "query_store_inventory",
                "search_store_policy",
                "log_unanswered_question",
            }

            # Tool 1: query_store_inventory
            inv_raw = await session.call_tool(
                "query_store_inventory",
                {"query": "Redmi K80 Pro"},
            )
            assert not inv_raw.isError
            inv_data = _extract_mcp_json(inv_raw)
            assert inv_data["matched_count"] == 1
            assert inv_data["items"][0]["sku_code"] == "RMK80P-512"
            assert inv_data["items"][0]["price"] == 3999.0
            assert inv_data["items"][0]["subsidy_discount"] == 500.0
            assert inv_data["items"][0]["final_price"] == 3499.0

            # Tool 2a: search_store_policy (active policy POL-01)
            pol_raw = await session.call_tool(
                "search_store_policy",
                {"query": "国补手机最高立减多少？"},
            )
            assert not pol_raw.isError
            pol_data = _extract_mcp_json(pol_raw)
            assert pol_data["outcome"] == "policy_qa"
            assert pol_data["is_expired_blocked"] is False
            assert pol_data["valid_policies"][0]["policy_code"] == "POL-01"

            # Tool 2b: search_store_policy (expired policy POL-06 开学季)
            exp_raw = await session.call_tool(
                "search_store_policy",
                {"query": "开学季学生证买手机还送耳机吗？", "as_of_date": "2026-12-13"},
            )
            assert not exp_raw.isError
            exp_data = _extract_mcp_json(exp_raw)
            assert exp_data["outcome"] == "policy_expired"
            assert exp_data["is_expired_blocked"] is True
            assert any(p["policy_code"] == "POL-06" for p in exp_data["expired_policies"])

            # Tool 3: log_unanswered_question
            log_raw = await session.call_tool(
                "log_unanswered_question",
                {
                    "question": "门店能否开具13%增值税专用发票对公转账？",
                    "thread_id": "mcp-e2e-thread",
                    "top_score": 0.12,
                },
            )
            assert not log_raw.isError
            log_data = _extract_mcp_json(log_raw)
            assert log_data["created"] is True
            assert log_data["status"] == "open"
            assert log_data["id"] >= 1
