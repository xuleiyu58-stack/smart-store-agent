"use client";

import type { ApprovalStatus, ChatIntent, EvalCategory } from "@/lib/types";

const INTENT_META: Record<
  ChatIntent,
  { label: string; className: string }
> = {
  policy_qa: {
    label: "政策 RAG",
    className: "border-emerald-200 bg-emerald-50 text-emerald-800",
  },
  policy_expired: {
    label: "过期硬拦截",
    className: "border-rose-200 bg-rose-50 text-rose-700",
  },
  product_lookup: {
    label: "实时查库",
    className: "border-brand-200 bg-brand-50 text-brand-700",
  },
  approval_required: {
    label: "待人工审批",
    className: "border-amber-200 bg-amber-50 text-amber-800",
  },
  unanswered: {
    label: "库外拒答",
    className: "border-slate-300 bg-slate-100 text-slate-700",
  },
  write_refused: {
    label: "安全拒答",
    className: "border-rose-200 bg-rose-50 text-rose-700",
  },
};

export function IntentBadge({ intent }: { intent: ChatIntent }) {
  const meta = INTENT_META[intent] ?? {
    label: intent,
    className: "border-slate-200 bg-slate-50 text-slate-700",
  };
  return (
    <span
      className={`inline-flex items-center rounded-md border px-2 py-0.5 text-[11px] font-medium leading-4 ${meta.className}`}
    >
      {meta.label}
    </span>
  );
}

export function CategoryLabel(category: EvalCategory): string {
  const map: Record<EvalCategory, string> = {
    policy_qa: "正常政策",
    policy_expired: "过期政策",
    product_lookup: "库存查询",
    unanswered: "库外拒答",
    write_refused: "安全拦截",
  };
  return map[category];
}

export function ApprovalStatusBadge({ status }: { status: ApprovalStatus }) {
  const map: Record<ApprovalStatus, { label: string; cls: string }> = {
    pending: {
      label: "待审批",
      cls: "border-amber-200 bg-amber-50 text-amber-800",
    },
    approved: {
      label: "已批准",
      cls: "border-emerald-200 bg-emerald-50 text-emerald-800",
    },
    rejected: {
      label: "已拒绝",
      cls: "border-rose-200 bg-rose-50 text-rose-700",
    },
  };
  const info = map[status];
  return (
    <span
      className={`inline-flex items-center rounded-md border px-2 py-0.5 text-[11px] font-medium ${info.cls}`}
    >
      {info.label}
    </span>
  );
}

export function PolicyStatusBadge({
  isExpired,
  isActive,
}: {
  isExpired: boolean;
  isActive: boolean;
}) {
  if (isExpired) {
    return (
      <span className="inline-flex items-center rounded-md border border-rose-200 bg-rose-50 px-2 py-0.5 text-[11px] font-medium text-rose-700">
        已过期
      </span>
    );
  }
  if (!isActive) {
    return (
      <span className="inline-flex items-center rounded-md border border-slate-200 bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-600">
        已停用
      </span>
    );
  }
  return (
    <span className="inline-flex items-center rounded-md border border-emerald-200 bg-emerald-50 px-2 py-0.5 text-[11px] font-medium text-emerald-800">
      生效中
    </span>
  );
}
