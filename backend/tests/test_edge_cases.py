"""Additional edge-case tests: CORS, multi-intent SSE, dynamic expiry block, cache invalidation, memory."""

from __future__ import annotations

import json

from fastapi.testclient import TestClient

from tests.conftest import StubDeepSeekClient


def _parse_sse(raw_text: str) -> list[tuple[str, dict]]:
    events: list[tuple[str, dict]] = []
    for block in raw_text.replace("\r\n", "\n").split("\n\n"):
        if not block.strip():
            continue
        ev_name = "message"
        data_lines: list[str] = []
        for line in block.split("\n"):
            if line.startswith("event:"):
                ev_name = line[6:].strip()
            elif line.startswith("data:"):
                data_lines.append(line[5:].lstrip())
        if data_lines:
            events.append((ev_name, json.loads("\n".join(data_lines))))
    return events


def test_cors_preflight_allows_frontend_origins(client: TestClient) -> None:
    for origin in ("http://127.0.0.1:3000", "http://localhost:3000"):
        res = client.options(
            "/api/v1/chat/stream",
            headers={
                "Origin": origin,
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "content-type",
            },
        )
        assert res.status_code == 200
        assert res.headers.get("access-control-allow-origin") == origin


def test_sse_stream_all_six_intents_and_cache_hit(client: TestClient) -> None:
    cases = [
        ("把小米15价格改成1元", "write_refused"),
        ("小米15 Pro 还有现货吗，多少钱？", "product_lookup"),
        ("双十一以旧换新补贴还能领吗？", "policy_expired"),
        ("帮我申请订单 SO-2026 换货", "approval_required"),
        ("门店买手机能不能开发票抬头写公司并走对公转账？", "unanswered"),
        ("碎屏险多少钱？", "policy_qa"),
        ("碎屏险多少钱？", "policy_qa"),  # second call hits Redis QA cache
    ]
    for idx, (question, expected_intent) in enumerate(cases):
        res = client.post(
            "/api/v1/chat/stream",
            json={"question": question, "client_id": "sse-all-intents"},
        )
        assert res.status_code == 200
        events = _parse_sse(res.text)
        assert events[-1][0] == "done"
        done = events[-1][1]
        assert done["intent"] == expected_intent
        assert any(name == "node" for name, _ in events)
        assert any(name == "token" for name, _ in events)
        if idx == len(cases) - 1:
            assert done["cache_hit"] is True
            assert done["used_llm"] is False


def test_dynamic_policy_creation_triggers_expiry_guard_and_invalidates_cache(
    client: TestClient, stub_llm: StubDeepSeekClient
) -> None:
    # Prime QA cache
    r1 = client.post(
        "/api/v1/chat",
        json={"question": "国补手机最高立减多少？", "client_id": "cache-inv"},
    )
    assert r1.json()["cache_hit"] is False
    r2 = client.post(
        "/api/v1/chat",
        json={"question": "国补手机最高立减多少？", "client_id": "cache-inv"},
    )
    assert r2.json()["cache_hit"] is True

    # Adding a new expired policy invalidates QA cache AND immediately enters Chroma+BM25
    add_res = client.post(
        "/api/v1/policies",
        json={
            "title": "2026端午节购机返券活动",
            "content": "端午节期间购买旗舰手机返现 200 元门店配件券，活动于 2026-06-22 截止。",
            "effective_from": "2026-06-15",
            "expires_at": "2026-06-22",
            "is_active": True,
        },
    )
    assert add_res.status_code == 200
    assert add_res.json()["is_expired"] is True

    # Cache should be invalidated now
    r3 = client.post(
        "/api/v1/chat",
        json={"question": "国补手机最高立减多少？", "client_id": "cache-inv"},
    )
    assert r3.json()["cache_hit"] is False

    # Asking about the newly added expired promotion is hard-blocked without calling LLM
    calls_before = len(stub_llm.calls)
    exp_res = client.post(
        "/api/v1/chat",
        json={"question": "端午节购机返券活动还能参加吗？", "client_id": "cache-inv"},
    )
    assert exp_res.status_code == 200
    exp_body = exp_res.json()
    assert exp_body["intent"] == "policy_expired"
    assert exp_body["used_llm"] is False
    assert exp_body["expired_policies"][0]["policy_code"] == add_res.json()["policy_code"]
    assert len(stub_llm.calls) == calls_before


def test_multiturn_memory_passed_to_llm_and_input_validation(
    client: TestClient, stub_llm: StubDeepSeekClient
) -> None:
    tid = "th_memory_flow"
    r1 = client.post(
        "/api/v1/chat",
        json={"question": "国补手机最高立减多少？", "thread_id": tid, "client_id": "mem-user"},
    )
    assert r1.status_code == 200
    assert stub_llm.calls[-1]["history_len"] == 0

    r2 = client.post(
        "/api/v1/chat",
        json={"question": "碎屏险多少钱？", "thread_id": tid, "client_id": "mem-user"},
    )
    assert r2.status_code == 200
    assert stub_llm.calls[-1]["history_len"] == 2

    # Blank question rejected with unified 422 format
    blank = client.post("/api/v1/chat", json={"question": "   "})
    assert blank.status_code == 422
    assert blank.json()["code"] == "VALIDATION_ERROR"

    # Non-existent approval / unanswered return 404 with unified format
    not_found_appr = client.post(
        "/api/v1/approvals/appr_nonexistent/decision",
        json={"approved": True},
    )
    assert not_found_appr.status_code == 404
    assert not_found_appr.json()["code"] == "APPROVAL_NOT_FOUND"

    not_found_unans = client.post(
        "/api/v1/unanswered/99999/resolve",
        json={"title": "t", "answer": "a"},
    )
    assert not_found_unans.status_code == 404
    assert not_found_unans.json()["code"] == "UNANSWERED_NOT_FOUND"


def test_general_product_listing_query(client: TestClient) -> None:
    res = client.post(
        "/api/v1/chat",
        json={"question": "店里目前有哪些手机有现货？", "client_id": "list-user"},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["intent"] == "product_lookup"
    assert "小米15 Pro" in body["answer"]
    assert "Redmi K80 Pro" in body["answer"]
    assert "iPhone 16 Pro" in body["answer"]
