"""FastAPI application entrypoint, CORS, lifespan initialization, and unified error handlers."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from store_agent.agent.graph import StoreAgentRunner
from store_agent.api.admin import router as admin_router
from store_agent.api.chat import router as chat_router
from store_agent.api.deps import AppApiError, AppContainer
from store_agent.api.eval_obs import router as eval_obs_router
from store_agent.cache.redis_client import RedisCacheService
from store_agent.config import Settings, load_settings
from store_agent.db.seed import seed_initial_data
from store_agent.db.session import DatabaseManager
from store_agent.rag.llm import DeepSeekLLMClient
from store_agent.rag.store import PolicyRAGStore
from store_agent.schemas import HealthResponse

logger = logging.getLogger(__name__)


def build_container(
    settings: Settings,
    *,
    enable_redis: bool = True,
    ephemeral_chroma: bool = False,
) -> AppContainer:
    db = DatabaseManager(settings.database_url)
    db.create_all()

    rag = PolicyRAGStore(
        persist_dir=None if ephemeral_chroma else settings.chroma_persist_dir,
        ephemeral=ephemeral_chroma,
    )
    with db.session_scope() as session:
        seed_initial_data(session)
        rag.rebuild_from_session(session)

    cache = RedisCacheService(
        settings.redis_url,
        rate_limit_max=settings.rate_limit_max_requests,
        rate_limit_window=settings.rate_limit_window_seconds,
        enable_redis=enable_redis,
    )
    llm = DeepSeekLLMClient(settings)
    runner = StoreAgentRunner(
        settings=settings,
        db=db,
        cache=cache,
        rag=rag,
        llm=llm,
    )
    return AppContainer(
        settings=settings,
        db=db,
        cache=cache,
        rag=rag,
        llm=llm,
        runner=runner,
    )


def create_app(
    settings: Settings | None = None,
    *,
    enable_redis: bool = True,
    ephemeral_chroma: bool = False,
) -> FastAPI:
    cfg = settings or load_settings()

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        container = build_container(
            cfg,
            enable_redis=enable_redis,
            ephemeral_chroma=ephemeral_chroma,
        )
        application.state.container = container
        logger.info(
            "Smart Store Agent started (db=%s, redis=%s, llm=%s)",
            cfg.db_backend,
            container.cache.connected,
            cfg.llm_configured,
        )
        try:
            yield
        finally:
            container.close()

    application = FastAPI(
        title="Smart Store Agent (智店通)",
        version="0.1.0",
        description="面向线下数码/手机零售门店的 AI 智能导购与售后 Agent 后端服务",
        lifespan=lifespan,
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
        allow_headers=["*"],
    )

    # Unified error response format: {"detail": "...", "code": "..."}
    @application.exception_handler(AppApiError)
    async def handle_app_api_error(_request: Request, exc: AppApiError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": exc.detail, "code": exc.code},
        )

    @application.exception_handler(HTTPException)
    async def handle_http_exception(_request: Request, exc: HTTPException) -> JSONResponse:
        detail = exc.detail if isinstance(exc.detail, str) else "请求处理失败"
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": detail, "code": f"HTTP_{exc.status_code}"},
        )

    @application.exception_handler(RequestValidationError)
    async def handle_validation_error(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        first_err = exc.errors()[0] if exc.errors() else {}
        loc = ".".join(str(x) for x in first_err.get("loc", []))
        msg = first_err.get("msg", "请求参数校验失败")
        detail = f"参数校验失败（{loc}）：{msg}" if loc else f"参数校验失败：{msg}"
        return JSONResponse(
            status_code=422,
            content={"detail": detail, "code": "VALIDATION_ERROR"},
        )

    @application.exception_handler(Exception)
    async def handle_unexpected_error(_request: Request, exc: Exception) -> JSONResponse:
        logger.exception("Unhandled server exception: %s", exc)
        return JSONResponse(
            status_code=500,
            content={"detail": "服务内部异常，请稍后重试", "code": "INTERNAL_SERVER_ERROR"},
        )

    @application.get("/api/v1/health", response_model=HealthResponse, tags=["system"])
    def health(request: Request) -> HealthResponse:
        container: AppContainer = request.app.state.container
        return HealthResponse(
            status="ok",
            db_backend=container.settings.db_backend,
            redis_connected=container.cache.ping(),
            llm_configured=container.llm.configured,
        )

    application.include_router(chat_router)
    application.include_router(admin_router)
    application.include_router(eval_obs_router)

    return application


app = create_app()
