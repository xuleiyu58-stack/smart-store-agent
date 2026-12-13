# Smart Store Agent Backend (FastAPI + LangGraph + Chroma RAG + SQLAlchemy)
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONUTF8=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    TZ=Asia/Shanghai

WORKDIR /app/backend

# Minimal system packages required for cryptography / SQLite / timezone support
RUN apt-get update \
    && apt-get install -y --no-install-recommends tzdata ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# Install Python dependencies first for better layer caching
COPY pyproject.toml ./
COPY src ./src

# Editable install keeps store_agent.config.BACKEND_ROOT anchored at /app/backend
RUN pip install --no-cache-dir -e . \
    && mkdir -p /app/backend/data /app/eval

EXPOSE 8000

HEALTHCHECK --interval=15s --timeout=5s --start-period=20s --retries=5 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health', timeout=3)" || exit 1

CMD ["uvicorn", "store_agent.main:app", "--host", "0.0.0.0", "--port", "8000"]
