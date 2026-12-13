"""Chat endpoints: POST /api/v1/chat (JSON) and POST /api/v1/chat/stream (SSE)."""

from __future__ import annotations

import json
import logging

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse

from store_agent.api.deps import AppApiError, AppContainer, get_container
from store_agent.schemas import ChatRequest, ChatResponse

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1", tags=["chat"])


def _enforce_rate_limit(container: AppContainer, client_id: str) -> None:
    allowed, _count, retry_after = container.cache.check_rate_limit(client_id)
    if not allowed:
        raise AppApiError(
            status_code=429,
            detail=(
                f"请求过于频繁，已触发 Redis 限流保护（{container.cache.rate_limit_window} 秒内最多 "
                f"{container.cache.rate_limit_max} 次），请约 {retry_after} 秒后再试。"
            ),
            code="RATE_LIMITED",
        )


@router.post("/chat", response_model=ChatResponse)
def post_chat(
    req: ChatRequest,
    container: AppContainer = Depends(get_container),
) -> ChatResponse:
    _enforce_rate_limit(container, req.client_id)
    return container.runner.run_chat(req)


@router.post("/chat/stream")
async def post_chat_stream(
    req: ChatRequest,
    container: AppContainer = Depends(get_container),
) -> StreamingResponse:
    _enforce_rate_limit(container, req.client_id)

    async def event_generator():
        try:
            async for chunk in container.runner.stream_chat(req):
                yield chunk
        except Exception as exc:
            logger.exception("Unhandled error during SSE chat stream")
            payload = json.dumps(
                {"detail": f"流式响应处理异常：{exc}", "code": "STREAM_ERROR"},
                ensure_ascii=False,
            )
            yield f"event: error\ndata: {payload}\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
