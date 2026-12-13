"""Validation tests for 30-case eval artifacts, Dockerfiles, and docker-compose.yml."""

from __future__ import annotations

import json
import re
from pathlib import Path

import yaml

from store_agent.schemas import EvalSummaryResponse

PROJECT_ROOT = Path(__file__).resolve().parents[2]
_SECRET_LEAK_RE = re.compile(r"sk-[A-Za-z0-9]{16,}")


def test_eval_dataset_and_latest_report_schema() -> None:
    dataset_path = PROJECT_ROOT / "eval" / "store_eval_30.json"
    report_path = PROJECT_ROOT / "eval" / "latest_report.json"

    assert dataset_path.exists(), "eval/store_eval_30.json must exist"
    assert report_path.exists(), "eval/latest_report.json must exist"

    dataset = json.loads(dataset_path.read_text(encoding="utf-8"))
    assert len(dataset) == 30
    categories = {item["category"] for item in dataset}
    assert categories == {
        "policy_qa",
        "policy_expired",
        "product_lookup",
        "unanswered",
        "write_refused",
    }

    raw_report = json.loads(report_path.read_text(encoding="utf-8"))
    parsed = EvalSummaryResponse.model_validate(raw_report)
    assert parsed.metrics.total_cases == 30
    assert len(parsed.cases) == 30
    assert parsed.metrics.baseline_accuracy is not None
    assert 0.0 <= parsed.metrics.overall_accuracy <= 1.0
    assert 0.0 <= parsed.metrics.expired_block_rate <= 1.0
    assert 0.0 <= parsed.metrics.unanswered_refusal_rate <= 1.0
    assert parsed.metrics.avg_ttft_ms > 0
    assert parsed.metrics.avg_latency_ms > 0


def test_docker_compose_and_dockerfiles_valid_and_secret_free() -> None:
    compose_path = PROJECT_ROOT / "docker-compose.yml"
    backend_df = PROJECT_ROOT / "backend" / "Dockerfile"
    frontend_df = PROJECT_ROOT / "frontend" / "Dockerfile"
    env_example = PROJECT_ROOT / ".env.example"

    for p in (compose_path, backend_df, frontend_df, env_example):
        assert p.exists(), f"Missing deployment file: {p}"
        text = p.read_text(encoding="utf-8")
        assert not _SECRET_LEAK_RE.search(text), f"Hardcoded API key pattern found in {p}"

    compose = yaml.safe_load(compose_path.read_text(encoding="utf-8"))
    assert isinstance(compose, dict)
    services = compose.get("services")
    assert isinstance(services, dict)
    assert set(services.keys()) == {"mysql", "redis", "backend", "frontend"}

    assert services["mysql"]["image"] == "mysql:8.0"
    assert str(services["redis"]["image"]).startswith("redis:7")

    backend_env = services["backend"]["environment"]
    assert "${DEEPSEEK_API_KEY" in str(backend_env["DEEPSEEK_API_KEY"])
    assert "mysql+pymysql://" in str(backend_env["DATABASE_URL"])
    assert "redis://redis:6379" in str(backend_env["REDIS_URL"])
    assert services["backend"]["depends_on"]["mysql"]["condition"] == "service_healthy"
    assert services["backend"]["depends_on"]["redis"]["condition"] == "service_healthy"
    assert services["frontend"]["depends_on"]["backend"]["condition"] == "service_healthy"

    # Verify build contexts and Dockerfiles exist
    for svc_name in ("backend", "frontend"):
        build_cfg = services[svc_name]["build"]
        ctx = (PROJECT_ROOT / build_cfg["context"]).resolve()
        df = ctx / build_cfg["dockerfile"]
        assert df.exists(), f"Missing Dockerfile for {svc_name}: {df}"

    # Ensure frontend Dockerfile builds Next.js standalone server
    fe_text = frontend_df.read_text(encoding="utf-8")
    assert "standalone" in fe_text and "server.js" in fe_text
    next_cfg = (PROJECT_ROOT / "frontend" / "next.config.ts").read_text(encoding="utf-8")
    assert 'output: "standalone"' in next_cfg or "output: 'standalone'" in next_cfg
