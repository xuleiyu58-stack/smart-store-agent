"""Application service container and unified API exception helpers."""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import Request

from store_agent.agent.graph import StoreAgentRunner
from store_agent.cache.redis_client import RedisCacheService
from store_agent.config import Settings
from store_agent.db.session import DatabaseManager
from store_agent.rag.llm import DeepSeekLLMClient
from store_agent.rag.store import PolicyRAGStore


class AppApiError(Exception):
    """Domain HTTP error serialized strictly as {"detail": "...", "code": "..."}."""

    def __init__(self, status_code: int, detail: str, code: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail
        self.code = code


@dataclass
class AppContainer:
    settings: Settings
    db: DatabaseManager
    cache: RedisCacheService
    rag: PolicyRAGStore
    llm: DeepSeekLLMClient
    runner: StoreAgentRunner

    def close(self) -> None:
        self.runner.close()
        self.cache.close()
        self.db.dispose()


def get_container(request: Request) -> AppContainer:
    return request.app.state.container
