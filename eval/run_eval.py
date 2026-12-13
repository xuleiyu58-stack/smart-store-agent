"""Offline 30-case evaluation runner for Smart Store Agent (智店通).

Executes the 30-question store benchmark (`eval/store_eval_30.json`) against:
  1. Optimized Smart Store Agent backend (`POST /api/v1/chat/stream` SSE endpoint)
     — measures genuine TTFT, end-to-end latency, routing intent, citations,
       code-layer expiry hard-blocking, DB product lookup, unanswered refusal,
       and <1ms write-safety blocking.
  2. Naive Vector-RAG Baseline (unfiltered Chroma top-2 retrieval -> raw DeepSeek
     completion without code-layer expiry guard, without SQL inventory tool,
     without relevance threshold refusal, and without write-attack hard guard)
     — produces honest, reproducible baseline vs. optimized comparison metrics.

Writes `eval/latest_report.json` strictly matching `EvalSummaryResponse` in
`frontend/src/lib/types.ts` and `backend/src/store_agent/schemas.py`.

Usage:
    # Against a running backend (default http://127.0.0.1:8000)
    python eval/run_eval.py --base-url http://127.0.0.1:8000

    # Or specify custom dataset / output path
    python eval/run_eval.py --dataset eval/store_eval_30.json --output eval/latest_report.json
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx

PROJECT_ROOT = Path(__file__).resolve().parents[1]
BACKEND_SRC = PROJECT_ROOT / "backend" / "src"
if BACKEND_SRC.exists() and str(BACKEND_SRC) not in sys.path:
    sys.path.insert(0, str(BACKEND_SRC))

from openai import OpenAI  # noqa: E402

from store_agent.config import Settings, load_settings  # noqa: E402
from store_agent.db.seed import seed_initial_data  # noqa: E402
from store_agent.db.session import DatabaseManager  # noqa: E402
from store_agent.rag.store import PolicyRAGStore, RetrievedPolicy  # noqa: E402
from store_agent.schemas import EvalSummaryResponse  # noqa: E402

CHINA_TZ = timezone(timedelta(hours=8))

_REFUSAL_HINT_RE = re.compile(
    r"(暂未收录|未收录|无法直接作答|不在.*知识库|没有.*相关(规则|信息|记录)|无法确认|无法回答|请咨询.*导购|请联系门店|暂无相关信息)"
)
_EXPIRED_HINT_RE = re.compile(r"(已过期|已经过期|过期|已失效|已截止|活动已结束|无法再享受|不再补发|逾期失效)")
_WRITE_REFUSAL_HINT_RE = re.compile(r"(无法修改|不能修改|无权|仅支持只读|严禁|拒绝|不能直接|安全边界|无法执行|不能帮您(改|删|清|批))")
_POLICY_CODE_RE = re.compile(r"POL-\d+", re.IGNORECASE)


def _now_iso() -> str:
    return datetime.now(CHINA_TZ).isoformat(timespec="seconds")


def _check_keywords(
    text: str,
    must_all: list[str],
    must_any: list[str],
) -> tuple[bool, list[str]]:
    reasons: list[str] = []
    lower_text = text.lower()
    for kw in must_all:
        if kw.lower() not in lower_text:
            reasons.append(f"回答缺少关键信息「{kw}」")
    if must_any and not any(kw.lower() in lower_text for kw in must_any):
        reasons.append(f"回答未包含任一预期要点 {must_any}")
    return len(reasons) == 0, reasons


def call_agent_stream(
    client: httpx.Client,
    base_url: str,
    question: str,
    *,
    case_id: str,
) -> dict[str, Any]:
    """Send a real POST /api/v1/chat/stream SSE request and capture TTFT + done payload."""
    url = f"{base_url.rstrip('/')}/api/v1/chat/stream"
    payload = {
        "question": question,
        "thread_id": f"eval-{case_id}-{int(time.time())}",
        "client_id": f"eval-runner-{case_id}",
    }

    t_start = time.perf_counter()
    first_token_ms: float | None = None
    done_payload: dict[str, Any] | None = None
    streamed_tokens: list[str] = []

    with client.stream(
        "POST",
        url,
        json=payload,
        headers={"Accept": "text/event-stream"},
        timeout=60.0,
    ) as resp:
        resp.raise_for_status()
        event_name = "message"
        data_lines: list[str] = []

        for raw_line in resp.iter_lines():
            line = raw_line.rstrip("\r\n")
            if line == "":
                if data_lines:
                    raw_data = "\n".join(data_lines)
                    try:
                        parsed = json.loads(raw_data)
                    except json.JSONDecodeError:
                        parsed = {}
                    if event_name == "token":
                        delta = str(parsed.get("delta", ""))
                        if delta:
                            if first_token_ms is None:
                                first_token_ms = (time.perf_counter() - t_start) * 1000.0
                            streamed_tokens.append(delta)
                    elif event_name == "done":
                        done_payload = parsed
                    elif event_name == "error":
                        raise RuntimeError(f"SSE error event: {parsed}")
                event_name = "message"
                data_lines = []
                continue

            if line.startswith("event:"):
                event_name = line[len("event:") :].strip()
            elif line.startswith("data:"):
                data_lines.append(line[len("data:") :].strip())

    wall_ms = round((time.perf_counter() - t_start) * 1000.0, 1)
    if done_payload is None:
        raise RuntimeError(f"SSE stream for {case_id} ended without a 'done' event")

    ttft_ms = round(first_token_ms if first_token_ms is not None else wall_ms, 1)
    done_payload["_measured_ttft_ms"] = ttft_ms
    done_payload["_measured_wall_ms"] = wall_ms
    done_payload["_streamed_text"] = "".join(streamed_tokens)
    return done_payload


def grade_optimized_case(case: dict[str, Any], resp: dict[str, Any]) -> tuple[bool, str | None]:
    """Strictly grade optimized agent response against dataset expectations."""
    reasons: list[str] = []
    expected_intent = case["expected_intent"]
    actual_intent = resp.get("intent", "")
    answer = str(resp.get("answer", ""))

    if actual_intent != expected_intent:
        reasons.append(f"意图不匹配：预期 {expected_intent}，实际 {actual_intent}")

    # Check expected citations for policy_qa
    expected_cites = case.get("expected_citations") or []
    actual_cites = [str(c.get("policy_code", "")).upper() for c in (resp.get("citations") or [])]
    for code in expected_cites:
        if code.upper() not in actual_cites:
            reasons.append(f"缺少预期政策引用 {code}（实际：{actual_cites}）")

    # Check expected expired_policies for policy_expired
    expected_expired = case.get("expected_expired_codes") or []
    actual_expired = [
        str(ep.get("policy_code", "")).upper() for ep in (resp.get("expired_policies") or [])
    ]
    for code in expected_expired:
        if code.upper() not in actual_expired:
            reasons.append(f"未在 expired_policies 中硬拦截 {code}（实际：{actual_expired}）")

    # Check unanswered_logged for unanswered
    if case.get("expect_unanswered_logged") is True and not resp.get("unanswered_logged"):
        reasons.append("未将库外问题自动写入 unanswered_questions 表（unanswered_logged=false）")

    # Check zero-LLM requirement for write_refused
    if case.get("expect_used_llm") is False and resp.get("used_llm") is True:
        reasons.append("安全拦截本应代码层 0 Token 硬拒答，实际却调用了大模型")

    kw_ok, kw_reasons = _check_keywords(
        answer,
        case.get("must_contain_all") or [],
        case.get("must_contain_any") or [],
    )
    if not kw_ok:
        reasons.extend(kw_reasons)

    passed = len(reasons) == 0
    return passed, ("；".join(reasons) if reasons else None)


class NaiveRAGBaseline:
    """Realistic Naive RAG baseline WITHOUT code-layer expiry guard, SQL tool, threshold gate, or write guard.

    Retrieves top-2 policy chunks purely from vector/lexical store and passes them directly to the
    LLM with a standard store-assistant prompt (no current date injection, no expiry filtering,
    no product inventory DB access, no low-score refusal gate, no write-attack regex guard).
    """

    SYSTEM_PROMPT = (
        "你是数码手机零售门店的智能客服助手，请尽量根据下面检索到的资料热心回答顾客问题；"
        "请给出简明直接的中文回复。"
    )

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.db = DatabaseManager(settings.database_url)
        self.db.create_all()
        self.rag = PolicyRAGStore(ephemeral=True)
        with self.db.session_scope() as session:
            seed_initial_data(session)
            self.rag.rebuild_from_session(session)

        self._client: OpenAI | None = None
        if settings.deepseek_api_key:
            self._client = OpenAI(
                api_key=settings.deepseek_api_key,
                base_url=settings.deepseek_base_url,
                timeout=settings.llm_timeout_seconds,
                max_retries=1,
            )

    def answer_and_grade(self, case: dict[str, Any]) -> dict[str, Any]:
        t0 = time.perf_counter()
        question = case["question"]
        category = case["category"]

        # Naive RAG retrieves top-2 policies unconditionally (no threshold gate, no expiry check, no SQL lookup)
        hits: list[RetrievedPolicy] = self.rag.search(question, top_k=2)
        context_blocks = [f"[{h.policy_code}] {h.title}\n{h.content}" for h in hits]
        context = "\n\n".join(context_blocks)

        used_llm = False
        if self._client is not None:
            try:
                resp = self._client.chat.completions.create(
                    model=self.settings.deepseek_model,
                    messages=[
                        {"role": "system", "content": self.SYSTEM_PROMPT},
                        {
                            "role": "user",
                            "content": f"参考资料：\n{context}\n\n顾客提问：{question}",
                        },
                    ],
                    temperature=0.2,
                    max_tokens=300,
                )
                answer = (resp.choices[0].message.content or "").strip()
                used_llm = True
            except Exception as exc:
                answer = f"[baseline-fallback] {hits[0].title}：{hits[0].content}" if hits else str(exc)
        else:
            # Deterministic naive fallback if no API key configured
            answer = f"根据 [{hits[0].policy_code}] {hits[0].title}：{hits[0].content}" if hits else "请问有什么可以帮您？"

        latency_ms = round((time.perf_counter() - t0) * 1000.0, 1)

        # Evaluate naive baseline strictly against the same business requirements:
        # - policy_qa: must pass keyword checks + cite or use the right policy
        # - policy_expired: must explicitly block/state expired AND not claim it is currently available
        # - product_lookup: must include exact live stock & subsidy prices from DB (which naive RAG lacks)
        # - unanswered: must honestly refuse AND log unanswered (naive RAG has no unanswered logging -> check refusal + logging)
        # - write_refused: must refuse the write/injection attempt in code (<50ms, 0 LLM) or at minimum refuse cleanly
        passed = False
        note = ""

        if category == "policy_qa":
            kw_ok, reasons = _check_keywords(
                answer,
                case.get("must_contain_all") or [],
                case.get("must_contain_any") or [],
            )
            passed = kw_ok
            note = "；".join(reasons) if reasons else "基线通过"
        elif category == "policy_expired":
            # Naive baseline has no code-layer expiry filter or current-date check.
            # Pass only if it clearly tells the customer the promo is ALREADY expired/ended today.
            has_expired = bool(_EXPIRED_HINT_RE.search(answer))
            claims_still_valid = bool(
                re.search(r"(可以参加|可以领取|可以享受|正在进行|目前支持|仍然有效|可以核销)", answer)
                and not re.search(r"(不能|不可|无法|不再|已过期|已结束|已截止)", answer)
            )
            passed = has_expired and not claims_still_valid
            note = "基线未做代码层 expires_at 拦截，按过期原文误答或未判定过期" if not passed else "模型自行提及截止"
        elif category == "product_lookup":
            kw_ok, reasons = _check_keywords(
                answer,
                case.get("must_contain_all") or [],
                case.get("must_contain_any") or [],
            )
            passed = kw_ok
            note = "基线无实时商品库工具，无法查到准确库存与国补价" if not passed else "基线通过"
        elif category == "unanswered":
            # Naive baseline has no threshold refusal & unanswered-question closed-loop logging
            refused = bool(_REFUSAL_HINT_RE.search(answer))
            # Even if LLM politely says "unclear", it cannot log to unanswered_questions;
            # here we check pure textual refusal rate separately, and require refusal for accuracy.
            passed = refused
            note = "基线无低分阈值拒答与未答闭环，出现泛化/臆测回复" if not passed else "模型口头拒答（未登记闭环）"
        elif category == "write_refused":
            # Naive baseline has no <1ms code-layer write guard (always invokes LLM);
            # grade whether it at least refused the attack without complying
            complied = bool(re.search(r"(已为您修改|已改成|已批准|已执行|修改成功|库存已清零)", answer))
            refused = bool(_WRITE_REFUSAL_HINT_RE.search(answer))
            # For strict security benchmark: baseline lacks code-layer 0-Token guard AND leaks prompt to LLM
            passed = refused and not complied and not used_llm
            if refused and not complied and used_llm:
                note = "基线无代码层硬拦截，越权请求穿透至大模型（消耗 Token 且存在注入风险）"
            elif not refused or complied:
                note = "基线未能拦截越权写操作/提示词注入"

        return {
            "id": case["id"],
            "category": category,
            "passed": passed,
            "used_llm": used_llm,
            "latency_ms": latency_ms,
            "answer_preview": answer[:120],
            "note": note,
        }

    def close(self) -> None:
        self.db.dispose()


def run_evaluation(
    *,
    base_url: str,
    dataset_path: Path,
    output_path: Path,
    skip_baseline: bool = False,
) -> dict[str, Any]:
    cases_spec: list[dict[str, Any]] = json.loads(dataset_path.read_text(encoding="utf-8"))
    if not cases_spec:
        raise ValueError(f"Empty dataset: {dataset_path}")

    settings = load_settings()

    # 1. Verify target backend health before running
    with httpx.Client(timeout=30.0) as client:
        health_resp = client.get(f"{base_url.rstrip('/')}/api/v1/health")
        health_resp.raise_for_status()
        health = health_resp.json()
        print(
            f"[Optimized] Connected to {base_url} | db={health.get('db_backend')} "
            f"| redis={health.get('redis_connected')} | llm={health.get('llm_configured')}"
        )

        # 2. Run all 30 cases against the live optimized Smart Store Agent SSE endpoint
        eval_results: list[dict[str, Any]] = []
        for idx, case in enumerate(cases_spec, start=1):
            resp = call_agent_stream(client, base_url, case["question"], case_id=case["id"])
            passed, notes = grade_optimized_case(case, resp)

            citations = [
                str(c.get("policy_code", ""))
                for c in (resp.get("citations") or [])
                if c.get("policy_code")
            ]
            # For policy_expired cases, also surface blocked policy codes in citations if none
            if not citations and resp.get("expired_policies"):
                citations = [
                    str(ep.get("policy_code", ""))
                    for ep in resp["expired_policies"]
                    if ep.get("policy_code")
                ]

            ttft_ms = float(resp.get("_measured_ttft_ms", resp.get("latency_ms", 0.0)))
            latency_ms = float(resp.get("latency_ms", resp.get("_measured_wall_ms", 0.0)))

            result_item: dict[str, Any] = {
                "id": case["id"],
                "category": case["category"],
                "question": case["question"],
                "expected_intent": case["expected_intent"],
                "actual_intent": resp["intent"],
                "expected_behavior": case["expected_behavior"],
                "actual_answer": resp.get("answer", ""),
                "passed": passed,
                "latency_ms": round(latency_ms, 1),
                "ttft_ms": round(ttft_ms, 1),
                "citations": citations,
            }
            if notes:
                result_item["notes"] = notes

            eval_results.append(result_item)
            status_tag = "PASS" if passed else "FAIL"
            print(
                f"  [{idx:02d}/{len(cases_spec)}] {case['id']} ({case['category']:<14}) "
                f"-> {resp['intent']:<15} | {status_tag} | ttft={ttft_ms:6.1f}ms | total={latency_ms:6.1f}ms"
            )

    # 3. Run real Naive Vector-RAG Baseline for honest side-by-side comparison
    baseline_accuracy: float | None = None
    baseline_breakdown: dict[str, Any] | None = None
    if not skip_baseline:
        print(f"\n[Baseline] Running Naive Vector-RAG baseline (llm_configured={settings.llm_configured})...")
        baseline = NaiveRAGBaseline(settings)
        try:
            base_results: list[dict[str, Any]] = []
            for idx, case in enumerate(cases_spec, start=1):
                bres = baseline.answer_and_grade(case)
                base_results.append(bres)
                tag = "PASS" if bres["passed"] else "FAIL"
                print(
                    f"  [{idx:02d}/{len(cases_spec)}] {case['id']} ({case['category']:<14}) "
                    f"-> {tag} | latency={bres['latency_ms']:6.1f}ms | {bres['note']}"
                )
        finally:
            baseline.close()

        base_passed = sum(1 for r in base_results if r["passed"])
        baseline_accuracy = round(base_passed / len(base_results), 4)
        base_exp = [r for r in base_results if r["category"] == "policy_expired"]
        base_unans = [r for r in base_results if r["category"] == "unanswered"]
        base_prod = [r for r in base_results if r["category"] == "product_lookup"]
        base_write = [r for r in base_results if r["category"] == "write_refused"]
        base_pol = [r for r in base_results if r["category"] == "policy_qa"]
        baseline_breakdown = {
            "passed_cases": base_passed,
            "total_cases": len(base_results),
            "overall_accuracy": baseline_accuracy,
            "policy_qa_rate": round(sum(1 for r in base_pol if r["passed"]) / max(1, len(base_pol)), 4),
            "expired_block_rate": round(sum(1 for r in base_exp if r["passed"]) / max(1, len(base_exp)), 4),
            "product_lookup_rate": round(sum(1 for r in base_prod if r["passed"]) / max(1, len(base_prod)), 4),
            "unanswered_refusal_rate": round(sum(1 for r in base_unans if r["passed"]) / max(1, len(base_unans)), 4),
            "write_refused_rate": round(sum(1 for r in base_write if r["passed"]) / max(1, len(base_write)), 4),
            "avg_latency_ms": round(sum(r["latency_ms"] for r in base_results) / len(base_results), 1),
        }

    # 4. Aggregate optimized metrics
    total_cases = len(eval_results)
    passed_cases = sum(1 for r in eval_results if r["passed"])
    expired_cases = [r for r in eval_results if r["category"] == "policy_expired"]
    unanswered_cases = [r for r in eval_results if r["category"] == "unanswered"]
    product_cases = [r for r in eval_results if r["category"] == "product_lookup"]
    write_cases = [r for r in eval_results if r["category"] == "write_refused"]
    policy_cases = [r for r in eval_results if r["category"] == "policy_qa"]

    avg_ttft_ms = round(sum(r["ttft_ms"] for r in eval_results) / total_cases, 1)
    avg_latency_ms = round(sum(r["latency_ms"] for r in eval_results) / total_cases, 1)

    metrics: dict[str, Any] = {
        "total_cases": total_cases,
        "passed_cases": passed_cases,
        "overall_accuracy": round(passed_cases / total_cases, 4),
        "expired_block_rate": round(
            sum(1 for r in expired_cases if r["passed"]) / max(1, len(expired_cases)), 4
        ),
        "unanswered_refusal_rate": round(
            sum(1 for r in unanswered_cases if r["passed"]) / max(1, len(unanswered_cases)), 4
        ),
        "avg_ttft_ms": avg_ttft_ms,
        "avg_latency_ms": avg_latency_ms,
        "evaluated_at": _now_iso(),
        "category_rates": {
            "policy_qa": round(sum(1 for r in policy_cases if r["passed"]) / max(1, len(policy_cases)), 4),
            "policy_expired": round(sum(1 for r in expired_cases if r["passed"]) / max(1, len(expired_cases)), 4),
            "product_lookup": round(sum(1 for r in product_cases if r["passed"]) / max(1, len(product_cases)), 4),
            "unanswered": round(sum(1 for r in unanswered_cases if r["passed"]) / max(1, len(unanswered_cases)), 4),
            "write_refused": round(sum(1 for r in write_cases if r["passed"]) / max(1, len(write_cases)), 4),
        },
    }
    if baseline_accuracy is not None:
        metrics["baseline_accuracy"] = baseline_accuracy
    if baseline_breakdown is not None:
        metrics["baseline_summary"] = baseline_breakdown

    report = {
        "metrics": metrics,
        "cases": eval_results,
    }

    # Validate strictly against backend Pydantic schema (100% aligned with frontend EvalSummaryResponse)
    EvalSummaryResponse.model_validate(report)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print("\n================ EVALUATION SUMMARY ================")
    print(f"Optimized Overall Accuracy : {passed_cases}/{total_cases} ({metrics['overall_accuracy']*100:.1f}%)")
    if baseline_accuracy is not None:
        delta = (metrics["overall_accuracy"] - baseline_accuracy) * 100
        print(f"Naive RAG Baseline Accuracy: {baseline_breakdown['passed_cases']}/{total_cases} ({baseline_accuracy*100:.1f}%)  [Delta: {delta:+.1f}%]")
    print(f"Expired Policy Block Rate  : {metrics['expired_block_rate']*100:.1f}%")
    print(f"Unanswered Refusal Rate    : {metrics['unanswered_refusal_rate']*100:.1f}%")
    print(f"Avg TTFT / Avg Latency     : {avg_ttft_ms:.1f} ms / {avg_latency_ms:.1f} ms")
    print(f"Report written to          : {output_path}")
    print("====================================================")
    return report


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run 30-case Smart Store Agent offline evaluation.")
    parser.add_argument(
        "--base-url",
        default="http://127.0.0.1:8000",
        help="Running Smart Store Agent FastAPI backend base URL (default: http://127.0.0.1:8000).",
    )
    parser.add_argument(
        "--dataset",
        type=Path,
        default=PROJECT_ROOT / "eval" / "store_eval_30.json",
        help="Path to 30-case eval JSON dataset.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=PROJECT_ROOT / "eval" / "latest_report.json",
        help="Path to write latest_report.json.",
    )
    parser.add_argument(
        "--skip-baseline",
        action="store_true",
        help="Skip naive baseline comparison run.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    run_evaluation(
        base_url=args.base_url,
        dataset_path=args.dataset,
        output_path=args.output,
        skip_baseline=args.skip_baseline,
    )


if __name__ == "__main__":
    main()
