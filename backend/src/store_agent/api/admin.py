"""Admin endpoints: HITL approvals, unanswered resolution, products CRUD, and policies CRUD."""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from store_agent.api.deps import AppApiError, AppContainer, get_container
from store_agent.db.models import (
    AftersaleApproval,
    Policy,
    Product,
    UnansweredQuestion,
)
from store_agent.db.session import format_dt, now_cn
from store_agent.rag.guard import is_policy_expired
from store_agent.schemas import (
    ApprovalDecisionRequest,
    ApprovalDecisionResponse,
    ApprovalItem,
    ApprovalListResponse,
    ApprovalStatus,
    PolicyCreateRequest,
    PolicyItem,
    PolicyListResponse,
    ProductCreateRequest,
    ProductItem,
    ProductListResponse,
    ProductUpdateRequest,
    ResolveUnansweredRequest,
    ResolveUnansweredResponse,
    UnansweredListResponse,
    UnansweredQuestionItem,
    UnansweredStatus,
)

router = APIRouter(prefix="/api/v1", tags=["admin"])
_POL_NUM_RE = re.compile(r"^POL-(\d+)$", re.IGNORECASE)


def _next_policy_code(session: Session) -> str:
    codes = list(session.scalars(select(Policy.policy_code)).all())
    max_num = 0
    for code in codes:
        m = _POL_NUM_RE.match(code.strip())
        if m:
            max_num = max(max_num, int(m.group(1)))
    return f"POL-{max_num + 1:02d}"


def _serialize_approval(row: AftersaleApproval) -> ApprovalItem:
    return ApprovalItem(
        approval_id=row.approval_id,
        thread_id=row.thread_id,
        order_no=row.order_no,
        action_type=row.action_type,
        reason=row.reason,
        status=row.status,  # type: ignore[arg-type]
        reviewer_note=row.reviewer_note,
        created_at=format_dt(row.created_at) or "",
        decided_at=format_dt(row.decided_at),
    )


def _serialize_unanswered(row: UnansweredQuestion) -> UnansweredQuestionItem:
    return UnansweredQuestionItem(
        id=row.id,
        question=row.question,
        thread_id=row.thread_id,
        top_score=row.top_score,
        status=row.status,  # type: ignore[arg-type]
        resolved_answer=row.resolved_answer,
        resolved_policy_code=row.resolved_policy_code,
        created_at=format_dt(row.created_at) or "",
        resolved_at=format_dt(row.resolved_at),
    )


def _serialize_product(row: Product) -> ProductItem:
    return ProductItem(
        id=row.id,
        sku_code=row.sku_code,
        name=row.name,
        brand=row.brand,
        spec=row.spec,
        price=float(row.price),
        subsidy_eligible=bool(row.subsidy_eligible),
        stock=int(row.stock),
        updated_at=format_dt(row.updated_at),
    )


def _serialize_policy(row: Policy) -> PolicyItem:
    return PolicyItem(
        id=row.id,
        policy_code=row.policy_code,
        title=row.title,
        content=row.content,
        effective_from=row.effective_from.isoformat(),
        expires_at=row.expires_at.isoformat() if row.expires_at else None,
        is_expired=is_policy_expired(row.expires_at),
        is_active=bool(row.is_active),
        created_at=format_dt(row.created_at),
    )


# --- 1. HITL Approvals ---
@router.get("/approvals", response_model=ApprovalListResponse)
def list_approvals(
    status: ApprovalStatus | None = Query(default=None),
    container: AppContainer = Depends(get_container),
) -> ApprovalListResponse:
    with container.db.session_scope() as session:
        stmt = select(AftersaleApproval).order_by(
            AftersaleApproval.created_at.desc(), AftersaleApproval.id.desc()
        )
        if status is not None:
            stmt = stmt.where(AftersaleApproval.status == status)
        rows = list(session.scalars(stmt).all())
    return ApprovalListResponse(items=[_serialize_approval(r) for r in rows])


@router.post("/approvals/{approval_id}/decision", response_model=ApprovalDecisionResponse)
def decide_approval(
    approval_id: str,
    payload: ApprovalDecisionRequest,
    container: AppContainer = Depends(get_container),
) -> ApprovalDecisionResponse:
    with container.db.session_scope() as session:
        row = session.scalar(
            select(AftersaleApproval).where(AftersaleApproval.approval_id == approval_id)
        )
        if row is None:
            raise AppApiError(404, f"审批单 {approval_id} 不存在", "APPROVAL_NOT_FOUND")
        if row.status != "pending":
            raise AppApiError(
                409,
                f"审批单 {approval_id} 已处理（状态：{row.status}），不可重复提交决策",
                "APPROVAL_ALREADY_DECIDED",
            )

        thread_id = row.thread_id
        order_no = row.order_no
        action_type = row.action_type

        resumed_answer = container.runner.resume_approval(
            thread_id=thread_id,
            approval_id=approval_id,
            order_no=order_no,
            action_type=action_type,
            approved=payload.approved,
            reviewer_note=payload.reviewer_note,
        )

        decided_time = now_cn()
        new_status: ApprovalStatus = "approved" if payload.approved else "rejected"
        row.status = new_status
        row.reviewer_note = (payload.reviewer_note or "").strip() or (
            "同意办理" if payload.approved else "已拒绝"
        )
        row.decided_at = decided_time
        session.flush()

    return ApprovalDecisionResponse(
        approval_id=approval_id,
        status=new_status,
        resumed_answer=resumed_answer,
        decided_at=format_dt(decided_time) or "",
    )


# --- 2. Unanswered Question Closed Loop ---
@router.get("/unanswered", response_model=UnansweredListResponse)
def list_unanswered(
    status: UnansweredStatus | None = Query(default=None),
    container: AppContainer = Depends(get_container),
) -> UnansweredListResponse:
    with container.db.session_scope() as session:
        stmt = select(UnansweredQuestion).order_by(
            UnansweredQuestion.created_at.desc(), UnansweredQuestion.id.desc()
        )
        if status is not None:
            stmt = stmt.where(UnansweredQuestion.status == status)
        rows = list(session.scalars(stmt).all())
    return UnansweredListResponse(items=[_serialize_unanswered(r) for r in rows])


@router.post("/unanswered/{question_id}/resolve", response_model=ResolveUnansweredResponse)
def resolve_unanswered(
    question_id: int,
    payload: ResolveUnansweredRequest,
    container: AppContainer = Depends(get_container),
) -> ResolveUnansweredResponse:
    with container.db.session_scope() as session:
        row = session.get(UnansweredQuestion, question_id)
        if row is None:
            raise AppApiError(404, f"未答问题 #{question_id} 不存在", "UNANSWERED_NOT_FOUND")
        if row.status == "resolved":
            raise AppApiError(
                409,
                f"未答问题 #{question_id} 已完成补录（关联政策 {row.resolved_policy_code}）",
                "UNANSWERED_ALREADY_RESOLVED",
            )

        policy_code = _next_policy_code(session)
        today = now_cn().date()
        expires_date = date.fromisoformat(payload.expires_at) if payload.expires_at else None

        # Combine original customer question context + standard answer so semantic/BM25 recall is high
        policy_content = f"常见咨询：{row.question}\n门店标准答复：{payload.answer}"
        new_policy = Policy(
            policy_code=policy_code,
            title=payload.title,
            content=policy_content,
            effective_from=today,
            expires_at=expires_date,
            is_active=True,
        )
        session.add(new_policy)

        row.status = "resolved"
        row.resolved_answer = payload.answer
        row.resolved_policy_code = policy_code
        row.resolved_at = now_cn()
        session.flush()

        # Sync Chroma vector store + BM25 index and invalidate stale QA cache
        container.rag.rebuild_from_session(session)

    container.cache.invalidate_qa_cache()
    return ResolveUnansweredResponse(
        id=question_id,
        status="resolved",
        policy_code=policy_code,
    )


# --- 3. Products CRUD ---
@router.get("/products", response_model=ProductListResponse)
def list_products(container: AppContainer = Depends(get_container)) -> ProductListResponse:
    with container.db.session_scope() as session:
        rows = list(session.scalars(select(Product).order_by(Product.id.asc())).all())
    return ProductListResponse(items=[_serialize_product(r) for r in rows])


@router.post("/products", response_model=ProductItem)
def create_product(
    payload: ProductCreateRequest,
    container: AppContainer = Depends(get_container),
) -> ProductItem:
    sku_upper = payload.sku_code.strip().upper()
    with container.db.session_scope() as session:
        existing = session.scalar(select(Product).where(Product.sku_code == sku_upper))
        if existing is not None:
            raise AppApiError(400, f"SKU 编码 {sku_upper} 已存在", "DUPLICATE_SKU")

        prod = Product(
            sku_code=sku_upper,
            name=payload.name,
            brand=payload.brand,
            spec=payload.spec,
            price=Decimal(f"{payload.price:.2f}"),
            subsidy_eligible=payload.subsidy_eligible,
            stock=payload.stock,
        )
        session.add(prod)
        session.flush()
        session.refresh(prod)
        return _serialize_product(prod)


@router.put("/products/{product_id}", response_model=ProductItem)
def update_product(
    product_id: int,
    payload: ProductUpdateRequest,
    container: AppContainer = Depends(get_container),
) -> ProductItem:
    with container.db.session_scope() as session:
        prod = session.get(Product, product_id)
        if prod is None:
            raise AppApiError(404, f"商品 #{product_id} 不存在", "PRODUCT_NOT_FOUND")

        if payload.name is not None:
            prod.name = payload.name.strip()
        if payload.brand is not None:
            prod.brand = payload.brand.strip()
        if payload.spec is not None:
            prod.spec = payload.spec.strip()
        if payload.price is not None:
            prod.price = Decimal(f"{payload.price:.2f}")
        if payload.subsidy_eligible is not None:
            prod.subsidy_eligible = payload.subsidy_eligible
        if payload.stock is not None:
            prod.stock = payload.stock
        prod.updated_at = now_cn()

        session.flush()
        session.refresh(prod)
        return _serialize_product(prod)


# --- 4. Policies CRUD ---
@router.get("/policies", response_model=PolicyListResponse)
def list_policies(container: AppContainer = Depends(get_container)) -> PolicyListResponse:
    with container.db.session_scope() as session:
        rows = list(session.scalars(select(Policy).order_by(Policy.id.asc())).all())
    return PolicyListResponse(items=[_serialize_policy(r) for r in rows])


@router.post("/policies", response_model=PolicyItem)
def create_policy(
    payload: PolicyCreateRequest,
    container: AppContainer = Depends(get_container),
) -> PolicyItem:
    with container.db.session_scope() as session:
        code = payload.policy_code or _next_policy_code(session)
        existing = session.scalar(select(Policy).where(Policy.policy_code == code))
        if existing is not None:
            raise AppApiError(400, f"政策编号 {code} 已存在", "DUPLICATE_POLICY_CODE")

        effective_date = date.fromisoformat(payload.effective_from)
        expires_date = date.fromisoformat(payload.expires_at) if payload.expires_at else None
        if expires_date is not None and expires_date < effective_date:
            raise AppApiError(400, "政策截止日期不能早于生效日期", "INVALID_POLICY_DATE_RANGE")

        pol = Policy(
            policy_code=code,
            title=payload.title,
            content=payload.content,
            effective_from=effective_date,
            expires_at=expires_date,
            is_active=payload.is_active,
        )
        session.add(pol)
        session.flush()
        session.refresh(pol)

        # Refresh Chroma + BM25 index synchronously
        container.rag.rebuild_from_session(session)
        result = _serialize_policy(pol)

    container.cache.invalidate_qa_cache()
    return result
