"use client";

import { useState } from "react";
import { Check, Clock, MessageSquareQuote, X } from "lucide-react";
import type { ApprovalDecisionResponse, ApprovalItem } from "@/lib/types";
import { ApprovalStatusBadge } from "./StatusBadges";

interface ApprovalCardProps {
  item: ApprovalItem;
  onDecide: (
    approvalId: string,
    approved: boolean,
    note: string
  ) => Promise<ApprovalDecisionResponse>;
}

const ACTION_LABELS: Record<string, string> = {
  refund: "退货退款",
  exchange: "售后换新",
  return: "申请退货",
};

function formatDateTime(iso?: string | null) {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString("zh-CN", {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function ApprovalCard({ item, onDecide }: ApprovalCardProps) {
  const [note, setNote] = useState("");
  const [submitting, setSubmitting] = useState<"approve" | "reject" | null>(null);
  const [resumedResult, setResumedResult] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const handleAction = async (approved: boolean) => {
    setSubmitting(approved ? "approve" : "reject");
    setError(null);
    try {
      const res = await onDecide(item.approval_id, approved, note);
      setResumedResult(res.resumed_answer);
      setNote("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "提交审批失败");
    } finally {
      setSubmitting(null);
    }
  };

  return (
    <article className="rounded-xl border border-slate-200/90 bg-white p-4 shadow-card transition-shadow hover:shadow-elevated">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <span className="font-mono text-sm font-semibold text-slate-900">
            {item.order_no}
          </span>
          <span className="rounded border border-brand-200 bg-brand-50 px-2 py-0.5 text-[11px] font-medium text-brand-700">
            {ACTION_LABELS[item.action_type] ?? item.action_type}
          </span>
          <ApprovalStatusBadge status={item.status} />
        </div>

        <div className="flex flex-wrap items-center gap-3 font-mono text-[11px] text-slate-400">
          <span>{item.approval_id}</span>
          <span className="inline-flex items-center gap-1">
            <Clock className="h-3 w-3" />
            {formatDateTime(item.created_at)}
          </span>
        </div>
      </div>

      <p className="mt-2.5 text-[13px] leading-6 text-slate-700">{item.reason}</p>

      <div className="mt-2 font-mono text-[11px] text-slate-400">
        LangGraph thread_id: {item.thread_id}
      </div>

      {item.status === "pending" ? (
        <div className="mt-3.5 border-t border-slate-100 pt-3">
          <div className="flex flex-col gap-2.5 sm:flex-row sm:items-center">
            <input
              type="text"
              value={note}
              onChange={(e) => setNote(e.target.value)}
              placeholder="填写店主复核备注（可选，例如：核对收据无误，同意退货）"
              disabled={submitting !== null}
              className="flex-1 rounded-lg border border-slate-300/90 bg-white px-3 py-2 text-xs text-slate-900 placeholder:text-slate-400 focus:border-brand-600 focus:outline-none focus:ring-2 focus:ring-brand-600/15"
            />
            <div className="flex shrink-0 items-center gap-2">
              <button
                type="button"
                disabled={submitting !== null}
                onClick={() => handleAction(true)}
                className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3.5 py-2 text-xs font-semibold text-white transition-colors hover:bg-emerald-700 disabled:opacity-50"
              >
                <Check className="h-3.5 w-3.5" />
                {submitting === "approve" ? "恢复中..." : "批准"}
              </button>
              <button
                type="button"
                disabled={submitting !== null}
                onClick={() => handleAction(false)}
                className="inline-flex items-center gap-1.5 rounded-lg border border-rose-200 bg-rose-50 px-3.5 py-2 text-xs font-semibold text-rose-700 transition-colors hover:bg-rose-100 disabled:opacity-50"
              >
                <X className="h-3.5 w-3.5" />
                {submitting === "reject" ? "处理中..." : "拒绝"}
              </button>
            </div>
          </div>
          {error && <p className="mt-2 text-xs text-rose-600">{error}</p>}
        </div>
      ) : (
        <div className="mt-3 rounded-lg border border-slate-200/80 bg-slate-50/80 px-3 py-2 text-xs text-slate-600">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="font-medium text-slate-800">
              复核意见：{item.reviewer_note || "无备注"}
            </span>
            <span className="font-mono text-[11px] text-slate-400">
              处理于 {formatDateTime(item.decided_at)}
            </span>
          </div>
        </div>
      )}

      {resumedResult && (
        <div className="mt-3 flex items-start gap-2 rounded-lg border border-emerald-200 bg-emerald-50/90 px-3 py-2 text-xs text-emerald-900">
          <MessageSquareQuote className="mt-0.5 h-4 w-4 shrink-0 text-emerald-600" />
          <div>
            <span className="font-semibold">LangGraph 已恢复执行并生成回执：</span>
            <span>{resumedResult}</span>
          </div>
        </div>
      )}
    </article>
  );
}
