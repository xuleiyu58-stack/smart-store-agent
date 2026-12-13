"""Pytest fixtures for isolated, fast, deterministic Smart Store Agent backend testing."""

from __future__ import annotations

from collections.abc import AsyncIterator, Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from store_agent.config import Settings
from store_agent.main import create_app
from store_agent.rag.store import RetrievedPolicy


class StubDeepSeekClient:
    """Deterministic fake DeepSeek client for offline unit/integration tests."""

    def __init__(self) -> None:
        self.configured = True
        self.calls: list[dict] = []

    def generate_policy_answer(
        self,
        question: str,
        valid_policies: list[RetrievedPolicy],
        history: list[dict[str, str]] | None = None,
    ) -> tuple[str, bool]:
        self.calls.append(
            {
                "mode": "sync",
                "question": question,
                "policy_codes": [p.policy_code for p in valid_policies],
                "history_len": len(history or []),
            }
        )
        top = valid_policies[0]
        return f"根据门店现行政策 [{top.policy_code}] {top.title}：{top.content}", True

    async def stream_policy_answer(
        self,
        question: str,
        valid_policies: list[RetrievedPolicy],
        history: list[dict[str, str]] | None = None,
    ) -> AsyncIterator[tuple[str, bool]]:
        self.calls.append(
            {
                "mode": "stream",
                "question": question,
                "policy_codes": [p.policy_code for p in valid_policies],
                "history_len": len(history or []),
            }
        )
        top = valid_policies[0]
        full = f"根据 [{top.policy_code}] {top.title}：{top.content}"
        for idx in range(0, len(full), 12):
            yield full[idx : idx + 12], True


def make_test_settings(tmp_path: Path, *, rate_limit_max: int = 100) -> Settings:
    return Settings(
        database_url=f"sqlite:///{(tmp_path / 'test_store.db').as_posix()}",
        redis_url="",
        deepseek_api_key="",
        chroma_persist_dir=tmp_path / "chroma",
        checkpoint_db_path=tmp_path / "checkpoints.sqlite",
        eval_report_path=tmp_path / "latest_report.json",
        rate_limit_max_requests=rate_limit_max,
        rate_limit_window_seconds=60,
    )


@pytest.fixture()
def stub_llm() -> StubDeepSeekClient:
    return StubDeepSeekClient()


@pytest.fixture()
def client(tmp_path: Path, stub_llm: StubDeepSeekClient) -> Generator[TestClient, None, None]:
    settings = make_test_settings(tmp_path)
    app = create_app(settings=settings, enable_redis=False, ephemeral_chroma=True)
    with TestClient(app) as test_client:
        # Inject stub LLM into container & nodes so tests verify LLM calls without external HTTP
        container = app.state.container
        container.llm = stub_llm
        container.runner.llm = stub_llm
        container.runner.nodes.llm = stub_llm
        yield test_client
