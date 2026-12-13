"""Code-layer policy expiry hard guard and citation verifier (zero LLM leakage)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from typing import Literal

from store_agent.db.session import now_cn
from store_agent.rag.store import RetrievedPolicy
from store_agent.schemas import ExpiredPolicyNotice, PolicyCitation

_CITATION_CODE_RE = re.compile(r"\[?(POL-\d+)\]?", re.IGNORECASE)


def is_policy_expired(expires_at: date | str | None, today: date | None = None) -> bool:
    """Pure code-layer check: True iff expires_at is strictly earlier than today (UTC+8)."""
    if expires_at is None:
        return False
    ref_day = today or now_cn().date()
    exp_date = date.fromisoformat(expires_at) if isinstance(expires_at, str) else expires_at
    return exp_date < ref_day


@dataclass(slots=True)
class PolicyGuardDecision:
    outcome: Literal["policy_qa", "policy_expired", "unanswered"]
    valid_policies: list[RetrievedPolicy] = field(default_factory=list)
    expired_policies: list[ExpiredPolicyNotice] = field(default_factory=list)
    alternative_policies: list[RetrievedPolicy] = field(default_factory=list)
    top_score: float = 0.0
    blocked_summary: str = ""


def evaluate_policy_guard(
    retrieved: list[RetrievedPolicy],
    *,
    score_threshold: float = 0.32,
    today: date | None = None,
) -> PolicyGuardDecision:
    """Enforce code-layer relevance threshold and expiration hard-block before LLM call."""
    ref_day = today or now_cn().date()
    top_score = retrieved[0].score if retrieved else 0.0

    qualified = [p for p in retrieved if p.is_active and p.score >= score_threshold]
    if not qualified:
        return PolicyGuardDecision(
            outcome="unanswered",
            top_score=top_score,
        )

    expired_hits: list[RetrievedPolicy] = []
    valid_hits: list[RetrievedPolicy] = []
    for p in qualified:
        if is_policy_expired(p.expires_at, ref_day):
            expired_hits.append(p)
        else:
            valid_hits.append(p)

    # Hard block when the primary matched policy is expired OR no active policy survives
    top_hit = qualified[0]
    if is_policy_expired(top_hit.expires_at, ref_day) or not valid_hits:
        notices = [
            ExpiredPolicyNotice(
                policy_code=p.policy_code,
                title=p.title,
                expires_at=p.expires_at.isoformat() if p.expires_at else "",
            )
            for p in expired_hits
        ]
        alternatives = valid_hits[:2]
        blocked_answer = build_expired_block_answer(notices, alternatives)
        return PolicyGuardDecision(
            outcome="policy_expired",
            expired_policies=notices,
            alternative_policies=alternatives,
            top_score=top_score,
            blocked_summary=blocked_answer,
        )

    # Only non-expired, active policies may proceed to LLM synthesis
    return PolicyGuardDecision(
        outcome="policy_qa",
        valid_policies=valid_hits[:3],
        top_score=top_score,
    )


def build_expired_block_answer(
    expired: list[ExpiredPolicyNotice],
    alternatives: list[RetrievedPolicy],
) -> str:
    primary = expired[0]
    lines = [
        f"【政策过期硬拦截】您咨询的 **{primary.title}**（`{primary.policy_code}`）"
        f"已于 **{primary.expires_at}** 截止失效，系统已在代码层直接拦截，当前无法再享受或核销该过期活动。"
    ]
    if len(expired) > 1:
        others = "、".join(f"{e.title}（`{e.policy_code}`，截止 {e.expires_at}）" for e in expired[1:])
        lines.append(f"同时检索到以下已过期规则：{others}，均已自动屏蔽。")

    if alternatives:
        lines.append("\n如需办理相关业务，目前门店仍生效以下现行政策供参考：")
        for alt in alternatives:
            snippet = alt.content[:68] + ("..." if len(alt.content) > 68 else "")
            lines.append(f"- **{alt.title}**（`{alt.policy_code}`）：{snippet}")
    else:
        lines.append("\n如需了解门店最新现行优惠（如 2026 数码国补或常规以旧换新），可直接继续提问。")

    return "\n".join(lines)


def build_citations_for_policies(
    answer: str,
    valid_policies: list[RetrievedPolicy],
) -> list[PolicyCitation]:
    """Verify policy citations against the retrieved valid set and build citation objects."""
    by_code = {p.policy_code.upper(): p for p in valid_policies}
    mentioned_codes = [m.upper() for m in _CITATION_CODE_RE.findall(answer)]

    chosen_codes: list[str] = []
    for code in mentioned_codes:
        if code in by_code and code not in chosen_codes:
            chosen_codes.append(code)

    # Always cite at least the top valid matched policy when grounded in KB
    if not chosen_codes and valid_policies:
        chosen_codes.append(valid_policies[0].policy_code.upper())

    citations: list[PolicyCitation] = []
    for code in chosen_codes:
        pol = by_code[code]
        snippet = pol.content[:120] + ("..." if len(pol.content) > 120 else "")
        citations.append(
            PolicyCitation(
                policy_code=pol.policy_code,
                title=pol.title,
                snippet=snippet,
            )
        )
    return citations
