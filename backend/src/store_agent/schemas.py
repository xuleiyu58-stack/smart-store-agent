"""Pydantic v2 request and response schemas aligned 100% with frontend/src/lib/types.ts."""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

ChatIntent = Literal[
    "policy_qa",
    "policy_expired",
    "product_lookup",
    "approval_required",
    "unanswered",
    "write_refused",
]
ApprovalStatus = Literal["pending", "approved", "rejected"]
UnansweredStatus = Literal["open", "resolved"]
EvalCategory = Literal[
    "policy_qa",
    "policy_expired",
    "product_lookup",
    "unanswered",
    "write_refused",
]


def _validate_iso_date_str(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned:
        return None
    try:
        date.fromisoformat(cleaned)
    except ValueError as exc:
        raise ValueError("日期格式必须为 YYYY-MM-DD") from exc
    return cleaned


class HealthResponse(BaseModel):
    status: str = "ok"
    db_backend: str
    redis_connected: bool
    llm_configured: bool


class ExecutionStep(BaseModel):
    node: str
    label: str
    ms: float


class PolicyCitation(BaseModel):
    policy_code: str
    title: str
    snippet: str


class ExpiredPolicyNotice(BaseModel):
    policy_code: str
    title: str
    expires_at: str


class ChatRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=2000)
    thread_id: str | None = Field(default=None, max_length=64)
    client_id: str = Field(default="web-user-1", max_length=64)

    @field_validator("question")
    @classmethod
    def _strip_question(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("提问内容不能为空")
        return cleaned

    @field_validator("thread_id")
    @classmethod
    def _clean_thread_id(cls, v: str | None) -> str | None:
        if v is None:
            return None
        cleaned = v.strip()
        return cleaned or None

    @field_validator("client_id")
    @classmethod
    def _clean_client_id(cls, v: str) -> str:
        cleaned = v.strip()
        return cleaned or "web-user-1"


class ChatResponse(BaseModel):
    run_id: str
    trace_id: str
    thread_id: str
    intent: ChatIntent
    answer: str
    citations: list[PolicyCitation] = Field(default_factory=list)
    expired_policies: list[ExpiredPolicyNotice] = Field(default_factory=list)
    approval_id: str | None = None
    approval_status: ApprovalStatus | None = None
    unanswered_logged: bool = False
    used_llm: bool = False
    cache_hit: bool = False
    latency_ms: float
    steps: list[ExecutionStep] = Field(default_factory=list)


class ApprovalItem(BaseModel):
    approval_id: str
    thread_id: str
    order_no: str
    action_type: str
    reason: str
    status: ApprovalStatus
    reviewer_note: str | None = None
    created_at: str
    decided_at: str | None = None


class ApprovalListResponse(BaseModel):
    items: list[ApprovalItem]


class ApprovalDecisionRequest(BaseModel):
    approved: bool
    reviewer_note: str | None = Field(default=None, max_length=255)


class ApprovalDecisionResponse(BaseModel):
    approval_id: str
    status: ApprovalStatus
    resumed_answer: str
    decided_at: str


class UnansweredQuestionItem(BaseModel):
    id: int
    question: str
    thread_id: str
    top_score: float | None = None
    status: UnansweredStatus
    resolved_answer: str | None = None
    resolved_policy_code: str | None = None
    created_at: str
    resolved_at: str | None = None


class UnansweredListResponse(BaseModel):
    items: list[UnansweredQuestionItem]


class ResolveUnansweredRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=128)
    answer: str = Field(..., min_length=1, max_length=4000)
    expires_at: str | None = None

    @field_validator("title", "answer")
    @classmethod
    def _non_empty(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("字段内容不能为空")
        return cleaned

    @field_validator("expires_at")
    @classmethod
    def _valid_expires(cls, v: str | None) -> str | None:
        return _validate_iso_date_str(v)


class ResolveUnansweredResponse(BaseModel):
    id: int
    status: UnansweredStatus
    policy_code: str


class ProductItem(BaseModel):
    id: int
    sku_code: str
    name: str
    brand: str
    spec: str
    price: float
    subsidy_eligible: bool
    stock: int
    updated_at: str | None = None


class ProductListResponse(BaseModel):
    items: list[ProductItem]


class ProductCreateRequest(BaseModel):
    sku_code: str = Field(..., min_length=1, max_length=32)
    name: str = Field(..., min_length=1, max_length=128)
    brand: str = Field(..., min_length=1, max_length=64)
    spec: str = Field(..., min_length=1, max_length=64)
    price: float = Field(..., gt=0)
    subsidy_eligible: bool = True
    stock: int = Field(..., ge=0)

    @field_validator("sku_code", "name", "brand", "spec")
    @classmethod
    def _strip_required(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("字段不能为空")
        return cleaned


class ProductUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    brand: str | None = Field(default=None, min_length=1, max_length=64)
    spec: str | None = Field(default=None, min_length=1, max_length=64)
    price: float | None = Field(default=None, gt=0)
    subsidy_eligible: bool | None = None
    stock: int | None = Field(default=None, ge=0)


class PolicyItem(BaseModel):
    id: int
    policy_code: str
    title: str
    content: str
    effective_from: str
    expires_at: str | None = None
    is_expired: bool
    is_active: bool
    created_at: str | None = None


class PolicyListResponse(BaseModel):
    items: list[PolicyItem]


class PolicyCreateRequest(BaseModel):
    policy_code: str | None = Field(default=None, max_length=16)
    title: str = Field(..., min_length=1, max_length=128)
    content: str = Field(..., min_length=1, max_length=8000)
    effective_from: str
    expires_at: str | None = None
    is_active: bool = True

    @field_validator("title", "content")
    @classmethod
    def _strip_text(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("标题或正文不能为空")
        return cleaned

    @field_validator("policy_code")
    @classmethod
    def _clean_code(cls, v: str | None) -> str | None:
        if v is None:
            return None
        cleaned = v.strip().upper()
        return cleaned or None

    @field_validator("effective_from")
    @classmethod
    def _valid_effective(cls, v: str) -> str:
        parsed = _validate_iso_date_str(v)
        if parsed is None:
            raise ValueError("生效日期不能为空")
        return parsed

    @field_validator("expires_at")
    @classmethod
    def _valid_expires(cls, v: str | None) -> str | None:
        return _validate_iso_date_str(v)


class EvalMetrics(BaseModel):
    model_config = ConfigDict(extra="allow")

    total_cases: int = 0
    passed_cases: int = 0
    overall_accuracy: float = 0.0
    expired_block_rate: float = 0.0
    unanswered_refusal_rate: float = 0.0
    avg_ttft_ms: float = 0.0
    avg_latency_ms: float = 0.0
    baseline_accuracy: float | None = None
    evaluated_at: str = ""


class EvalCaseResult(BaseModel):
    model_config = ConfigDict(extra="allow")

    id: str
    category: EvalCategory
    question: str
    expected_intent: ChatIntent
    actual_intent: ChatIntent
    expected_behavior: str
    actual_answer: str
    passed: bool
    latency_ms: float
    ttft_ms: float | None = None
    citations: list[str] | None = None
    notes: str | None = None


class EvalSummaryResponse(BaseModel):
    metrics: EvalMetrics
    cases: list[EvalCaseResult] = Field(default_factory=list)


class AgentRunItem(BaseModel):
    id: int | None = None
    run_id: str
    trace_id: str
    thread_id: str
    question: str
    intent: ChatIntent
    used_llm: bool
    cache_hit: bool
    latency_ms: float
    steps: list[ExecutionStep] = Field(default_factory=list)
    status: str
    created_at: str


class AgentRunListResponse(BaseModel):
    items: list[AgentRunItem]
