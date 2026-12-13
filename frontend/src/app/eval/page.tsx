"use client";

import { Fragment, useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Clock,
  Cpu,
  Gauge,
  RefreshCw,
  ShieldAlert,
  Target,
  XCircle,
  Zap,
} from "lucide-react";
import {
  getAgentRuns,
  getEvalSummary,
  setMockMode,
  subscribeMockMode,
} from "@/lib/api";
import type {
  AgentRunItem,
  EvalCategory,
  EvalSummaryResponse,
} from "@/lib/types";
import { CategoryLabel, IntentBadge } from "@/components/StatusBadges";

const CATEGORIES: Array<{ key: "all" | EvalCategory; label: string }> = [
  { key: "all", label: "全部场景" },
  { key: "policy_qa", label: "正常政策" },
  { key: "policy_expired", label: "过期政策" },
  { key: "product_lookup", label: "库存查询" },
  { key: "unanswered", label: "库外拒答" },
  { key: "write_refused", label: "安全拦截" },
];

function formatPercent(val: number) {
  return `${(val * 100).toFixed(1)}%`;
}

function formatRunTime(iso: string) {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString("zh-CN", {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}

export default function EvalPage() {
  const [summary, setSummary] = useState<EvalSummaryResponse | null>(null);
  const [runs, setRuns] = useState<AgentRunItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [categoryFilter, setCategoryFilter] = useState<"all" | EvalCategory>("all");
  const [onlyFailed, setOnlyFailed] = useState(false);
  const [expandedCaseId, setExpandedCaseId] = useState<string | null>(null);
  const [expandedRunId, setExpandedRunId] = useState<string | null>(null);

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [evalRes, runsRes] = await Promise.all([
        getEvalSummary(),
        getAgentRuns(20),
      ]);
      setSummary(evalRes);
      setRuns(runsRes.items);
    } catch (err) {
      setError(err instanceof Error ? err.message : "加载评测与运行观测数据失败");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadData();
    return subscribeMockMode(() => {
      loadData();
    });
  }, [loadData]);

  const metrics = summary?.metrics;
  const cases = summary?.cases ?? [];

  const filteredCases = cases.filter((c) => {
    if (categoryFilter !== "all" && c.category !== categoryFilter) return false;
    if (onlyFailed && c.passed) return false;
    return true;
  });

  const categoryBreakdown = (
    ["policy_qa", "policy_expired", "product_lookup", "unanswered", "write_refused"] as EvalCategory[]
  ).map((cat) => {
    const items = cases.filter((c) => c.category === cat);
    const passed = items.filter((c) => c.passed).length;
    return {
      cat,
      label: CategoryLabel(cat),
      total: items.length,
      passed,
      rate: items.length > 0 ? passed / items.length : 0,
    };
  });

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-lg font-semibold tracking-tight text-slate-900">
            离线评测与运行观测中心
          </h1>
          <p className="mt-0.5 text-xs text-slate-500">
            读取 <code className="font-mono text-slate-700">eval/latest_report.json</code>{" "}
            30 题真实门店评测集与 <code className="font-mono text-slate-700">agent_runs</code> 链路观测日志
          </p>
        </div>

        <button
          type="button"
          onClick={loadData}
          disabled={loading}
          className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 shadow-card transition-colors hover:bg-slate-50 disabled:opacity-50"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
          刷新观测
        </button>
      </div>

      {error && (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs text-rose-800">
          <div className="flex items-center gap-2">
            <AlertCircle className="h-4 w-4 shrink-0 text-rose-600" />
            <span>{error}</span>
          </div>
          <button
            type="button"
            onClick={() => setMockMode(true)}
            className="rounded bg-white px-2.5 py-1 font-medium text-brand-700 ring-1 ring-rose-200"
          >
            切回 Mock 演示数据
          </button>
        </div>
      )}

      {/* Top 4 KPI Cards */}
      <section className="grid grid-cols-1 gap-3.5 sm:grid-cols-2 lg:grid-cols-4">
        <div className="rounded-xl border border-slate-200/90 bg-white p-4 shadow-card">
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium text-slate-500">总准确率</span>
            <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-brand-50 text-brand-600">
              <Target className="h-4 w-4" />
            </span>
          </div>
          <div className="mt-2 flex items-baseline gap-2">
            <span className="font-mono text-2xl font-bold tabular-nums text-slate-900">
              {metrics ? formatPercent(metrics.overall_accuracy) : "—"}
            </span>
            {metrics?.baseline_accuracy !== undefined && (
              <span className="rounded bg-emerald-50 px-1.5 py-0.5 font-mono text-[11px] font-medium text-emerald-700">
                +{((metrics.overall_accuracy - metrics.baseline_accuracy) * 100).toFixed(1)}% vs 基线
              </span>
            )}
          </div>
          <p className="mt-1 text-[11px] text-slate-500">
            {metrics
              ? `${metrics.passed_cases} / ${metrics.total_cases} 题通过`
              : "等待评测数据"}
          </p>
        </div>

        <div className="rounded-xl border border-slate-200/90 bg-white p-4 shadow-card">
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium text-slate-500">过期政策拦截率</span>
            <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-emerald-50 text-emerald-700">
              <ShieldAlert className="h-4 w-4" />
            </span>
          </div>
          <div className="mt-2 font-mono text-2xl font-bold tabular-nums text-emerald-700">
            {metrics ? formatPercent(metrics.expired_block_rate) : "—"}
          </div>
          <p className="mt-1 text-[11px] text-slate-500">
            代码层校验 expires_at 截止日硬拦截
          </p>
        </div>

        <div className="rounded-xl border border-slate-200/90 bg-white p-4 shadow-card">
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium text-slate-500">库外问题拒答率</span>
            <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-amber-50 text-amber-700">
              <AlertCircle className="h-4 w-4" />
            </span>
          </div>
          <div className="mt-2 font-mono text-2xl font-bold tabular-nums text-slate-900">
            {metrics ? formatPercent(metrics.unanswered_refusal_rate) : "—"}
          </div>
          <p className="mt-1 text-[11px] text-slate-500">
            低于相关性阈值诚实拒答并自动登记
          </p>
        </div>

        <div className="rounded-xl border border-slate-200/90 bg-white p-4 shadow-card">
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium text-slate-500">平均首字延迟 (TTFT)</span>
            <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-brand-50 text-brand-600">
              <Gauge className="h-4 w-4" />
            </span>
          </div>
          <div className="mt-2 flex items-baseline gap-1">
            <span className="font-mono text-2xl font-bold tabular-nums text-slate-900">
              {metrics ? metrics.avg_ttft_ms.toFixed(1) : "—"}
            </span>
            <span className="font-mono text-xs text-slate-500">ms</span>
          </div>
          <p className="mt-1 text-[11px] text-slate-500">
            {metrics ? `端到端均耗 ${metrics.avg_latency_ms.toFixed(1)} ms` : "—"}
          </p>
        </div>
      </section>

      {/* Category Breakdown Bar */}
      {cases.length > 0 && (
        <section className="rounded-xl border border-slate-200/90 bg-white p-4 shadow-card">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-xs font-semibold text-slate-800">5 类评测场景分项通过率</h2>
            {metrics?.evaluated_at && (
              <span className="font-mono text-[11px] text-slate-400">
                最近评测时间：{formatRunTime(metrics.evaluated_at)}
              </span>
            )}
          </div>
          <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-5">
            {categoryBreakdown.map((b) => (
              <button
                key={b.cat}
                type="button"
                onClick={() =>
                  setCategoryFilter(categoryFilter === b.cat ? "all" : b.cat)
                }
                className={`rounded-lg border p-2.5 text-left transition-colors ${
                  categoryFilter === b.cat
                    ? "border-brand-500 bg-brand-50/60"
                    : "border-slate-200/80 bg-slate-50/50 hover:bg-slate-50"
                }`}
              >
                <div className="flex items-center justify-between text-xs">
                  <span className="font-medium text-slate-800">{b.label}</span>
                  <span className="font-mono text-[11px] font-semibold tabular-nums text-slate-700">
                    {b.passed}/{b.total}
                  </span>
                </div>
                <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-slate-200">
                  <div
                    className={`h-full rounded-full ${
                      b.rate === 1
                        ? "bg-emerald-600"
                        : b.rate >= 0.8
                          ? "bg-brand-600"
                          : "bg-amber-500"
                    }`}
                    style={{ width: `${b.rate * 100}%` }}
                  />
                </div>
              </button>
            ))}
          </div>
        </section>
      )}

      {/* 30-Case Detailed Table */}
      <section className="rounded-xl border border-slate-200/90 bg-white shadow-card">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200/80 px-4 py-3.5">
          <div className="flex flex-wrap items-center gap-1.5">
            {CATEGORIES.map((c) => {
              const count =
                c.key === "all"
                  ? cases.length
                  : cases.filter((item) => item.category === c.key).length;
              const active = categoryFilter === c.key;
              return (
                <button
                  key={c.key}
                  type="button"
                  onClick={() => setCategoryFilter(c.key)}
                  className={`rounded-md px-2.5 py-1 text-xs font-medium transition-colors ${
                    active
                      ? "bg-brand-600 text-white"
                      : "bg-slate-100 text-slate-600 hover:bg-slate-200/70 hover:text-slate-900"
                  }`}
                >
                  {c.label} ({count})
                </button>
              );
            })}
          </div>

          <label className="inline-flex cursor-pointer items-center gap-1.5 text-xs text-slate-600">
            <input
              type="checkbox"
              checked={onlyFailed}
              onChange={(e) => setOnlyFailed(e.target.checked)}
              className="rounded border-slate-300 text-brand-600"
            />
            仅看未通过用例
          </label>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full min-w-[780px] border-collapse text-left text-xs">
            <thead>
              <tr className="border-b border-slate-200 bg-slate-50/90 text-[11px] font-semibold uppercase tracking-wide text-slate-500">
                <th className="w-10 px-3 py-2.5" />
                <th className="px-3 py-2.5">编号</th>
                <th className="px-3 py-2.5">分类</th>
                <th className="px-3 py-2.5">测试问题</th>
                <th className="px-3 py-2.5">实际路由</th>
                <th className="px-3 py-2.5">耗时</th>
                <th className="px-4 py-2.5 text-right">结果</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {filteredCases.map((item) => {
                const isExpanded = expandedCaseId === item.id;
                return (
                  <Fragment key={item.id}>
                    <tr
                      onClick={() => setExpandedCaseId(isExpanded ? null : item.id)}
                      className="cursor-pointer transition-colors hover:bg-slate-50/80"
                    >
                      <td className="px-3 py-2.5 text-slate-400">
                        {isExpanded ? (
                          <ChevronDown className="h-3.5 w-3.5" />
                        ) : (
                          <ChevronRight className="h-3.5 w-3.5" />
                        )}
                      </td>
                      <td className="px-3 py-2.5 font-mono text-[11px] font-medium text-slate-600">
                        {item.id}
                      </td>
                      <td className="px-3 py-2.5 text-slate-600">
                        {CategoryLabel(item.category)}
                      </td>
                      <td className="max-w-[340px] truncate px-3 py-2.5 font-medium text-slate-900">
                        {item.question}
                      </td>
                      <td className="px-3 py-2.5">
                        <IntentBadge intent={item.actual_intent} />
                      </td>
                      <td className="px-3 py-2.5 font-mono text-[11px] tabular-nums text-slate-600">
                        {item.latency_ms.toFixed(1)} ms
                      </td>
                      <td className="px-4 py-2.5 text-right">
                        {item.passed ? (
                          <span className="inline-flex items-center gap-1 rounded-md border border-emerald-200 bg-emerald-50 px-2 py-0.5 text-[11px] font-medium text-emerald-800">
                            <CheckCircle2 className="h-3 w-3" />
                            通过
                          </span>
                        ) : (
                          <span className="inline-flex items-center gap-1 rounded-md border border-rose-200 bg-rose-50 px-2 py-0.5 text-[11px] font-medium text-rose-700">
                            <XCircle className="h-3 w-3" />
                            未通过
                          </span>
                        )}
                      </td>
                    </tr>
                    {isExpanded && (
                      <tr className="bg-slate-50/85">
                        <td colSpan={7} className="px-5 py-3.5">
                          <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
                            <div className="rounded-lg border border-slate-200 bg-white p-3">
                              <div className="flex items-center justify-between text-[11px] font-semibold text-slate-500">
                                <span>预期行为</span>
                                <span className="font-mono text-slate-400">
                                  expected: {item.expected_intent}
                                </span>
                              </div>
                              <p className="mt-1.5 leading-5 text-slate-700">
                                {item.expected_behavior}
                              </p>
                            </div>
                            <div className="rounded-lg border border-slate-200 bg-white p-3">
                              <div className="flex items-center justify-between text-[11px] font-semibold text-slate-500">
                                <span>实际输出</span>
                                <span className="font-mono text-slate-400">
                                  actual: {item.actual_intent}
                                </span>
                              </div>
                              <p className="mt-1.5 leading-5 text-slate-800">
                                {item.actual_answer}
                              </p>
                              {item.citations && item.citations.length > 0 && (
                                <div className="mt-2 flex flex-wrap gap-1">
                                  {item.citations.map((code) => (
                                    <span
                                      key={code}
                                      className="rounded border border-emerald-200 bg-emerald-50 px-1.5 py-0.5 font-mono text-[10px] text-emerald-800"
                                    >
                                      [{code}]
                                    </span>
                                  ))}
                                </div>
                              )}
                            </div>
                          </div>
                          {item.notes && (
                            <div className="mt-2.5 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">
                              <span className="font-semibold">失败归因：</span>
                              {item.notes}
                            </div>
                          )}
                        </td>
                      </tr>
                    )}
                  </Fragment>
                );
              })}
            </tbody>
          </table>
        </div>
      </section>

      {/* Recent Agent Runs Table */}
      <section className="rounded-xl border border-slate-200/90 bg-white shadow-card">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200/80 px-4 py-3.5">
          <div>
            <h2 className="text-sm font-semibold text-slate-900">最近 Agent 运行记录</h2>
            <p className="mt-0.5 text-[11px] text-slate-500">
              在 /chat 页发送的新对话将实时同步至本观测表（点击行可展开节点耗时）
            </p>
          </div>
          <span className="font-mono text-[11px] text-slate-400">
            GET /api/v1/runs · 最近 {runs.length} 条
          </span>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full min-w-[820px] border-collapse text-left text-xs">
            <thead>
              <tr className="border-b border-slate-200 bg-slate-50/90 text-[11px] font-semibold uppercase tracking-wide text-slate-500">
                <th className="px-4 py-2.5">run_id / trace_id</th>
                <th className="px-3 py-2.5">顾客提问</th>
                <th className="px-3 py-2.5">意图</th>
                <th className="px-3 py-2.5">模型调用</th>
                <th className="px-3 py-2.5">缓存</th>
                <th className="px-3 py-2.5">总耗时</th>
                <th className="px-4 py-2.5 text-right">时间</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {runs.map((run) => {
                const isExpanded = expandedRunId === run.run_id;
                return (
                  <Fragment key={run.run_id}>
                    <tr
                      onClick={() =>
                        setExpandedRunId(isExpanded ? null : run.run_id)
                      }
                      className="cursor-pointer transition-colors hover:bg-slate-50/80"
                    >
                      <td className="px-4 py-2.5 font-mono text-[11px]">
                        <div className="font-medium text-slate-800">{run.run_id}</div>
                        <div className="text-[10px] text-slate-400">{run.trace_id}</div>
                      </td>
                      <td className="max-w-[260px] truncate px-3 py-2.5 font-medium text-slate-800">
                        {run.question}
                      </td>
                      <td className="px-3 py-2.5">
                        <IntentBadge intent={run.intent} />
                      </td>
                      <td className="px-3 py-2.5">
                        <span
                          className={`inline-flex items-center gap-1 rounded border px-1.5 py-0.5 text-[11px] font-medium ${
                            run.used_llm
                              ? "border-brand-200 bg-brand-50 text-brand-700"
                              : "border-slate-200 bg-slate-50 text-slate-600"
                          }`}
                        >
                          <Cpu className="h-3 w-3" />
                          {run.used_llm ? "DeepSeek" : "0 Token"}
                        </span>
                      </td>
                      <td className="px-3 py-2.5">
                        {run.cache_hit ? (
                          <span className="inline-flex items-center gap-1 rounded border border-amber-200 bg-amber-50 px-1.5 py-0.5 text-[11px] font-medium text-amber-800">
                            <Zap className="h-3 w-3" />
                            命中
                          </span>
                        ) : (
                          <span className="text-slate-400">—</span>
                        )}
                      </td>
                      <td className="px-3 py-2.5 font-mono text-[11px] tabular-nums text-slate-700">
                        <span className="inline-flex items-center gap-1">
                          <Clock className="h-3 w-3 text-slate-400" />
                          {run.latency_ms.toFixed(1)} ms
                        </span>
                      </td>
                      <td className="px-4 py-2.5 text-right font-mono text-[11px] text-slate-400">
                        {formatRunTime(run.created_at)}
                      </td>
                    </tr>
                    {isExpanded && run.steps && run.steps.length > 0 && (
                      <tr className="bg-slate-50/80">
                        <td colSpan={7} className="px-5 py-3">
                          <div className="flex flex-wrap items-center gap-2">
                            {run.steps.map((s, idx) => (
                              <div
                                key={`${run.run_id}-${s.node}-${idx}`}
                                className="inline-flex items-center gap-1.5 rounded-md border border-slate-200 bg-white px-2.5 py-1 text-[11px]"
                              >
                                <span className="font-mono text-slate-400">
                                  {idx + 1}.
                                </span>
                                <span className="font-medium text-slate-800">
                                  {s.label}
                                </span>
                                <span className="font-mono text-brand-700">
                                  {s.ms.toFixed(1)}ms
                                </span>
                              </div>
                            ))}
                          </div>
                        </td>
                      </tr>
                    )}
                  </Fragment>
                );
              })}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
