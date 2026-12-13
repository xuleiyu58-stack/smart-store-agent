"use client";

import { useState } from "react";
import {
  ChevronDown,
  ChevronRight,
  Clock,
  Cpu,
  GitBranch,
  Zap,
} from "lucide-react";
import type { ExecutionStep } from "@/lib/types";

interface ExecutionTimelineProps {
  steps: ExecutionStep[];
  latencyMs?: number;
  usedLlm?: boolean;
  cacheHit?: boolean;
  runId?: string;
  traceId?: string;
  isStreaming?: boolean;
}

export function ExecutionTimeline({
  steps,
  latencyMs,
  usedLlm,
  cacheHit,
  runId,
  traceId,
  isStreaming = false,
}: ExecutionTimelineProps) {
  const [expanded, setExpanded] = useState(isStreaming);

  if (steps.length === 0 && !isStreaming) return null;

  const totalStepMs = steps.reduce((acc, s) => acc + s.ms, 0);
  const displayTotal = latencyMs ?? totalStepMs;
  const maxMs = Math.max(...steps.map((s) => s.ms), 1);

  return (
    <div className="mt-3 rounded-lg border border-slate-200/90 bg-slate-50/75 text-xs">
      <button
        type="button"
        onClick={() => setExpanded((prev) => !prev)}
        className="flex w-full flex-wrap items-center justify-between gap-2 px-3 py-2 text-left transition-colors hover:bg-slate-100/70"
      >
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-slate-400">
            {expanded || isStreaming ? (
              <ChevronDown className="h-3.5 w-3.5" />
            ) : (
              <ChevronRight className="h-3.5 w-3.5" />
            )}
          </span>
          <span className="inline-flex items-center gap-1 font-medium text-slate-700">
            <GitBranch className="h-3.5 w-3.5 text-brand-600" />
            执行链路
          </span>
          <span className="rounded bg-white px-1.5 py-0.5 font-mono text-[11px] text-slate-600 ring-1 ring-slate-200">
            {steps.length} 节点
          </span>
          {cacheHit && (
            <span className="inline-flex items-center gap-1 rounded border border-amber-200 bg-amber-50 px-1.5 py-0.5 text-[11px] font-medium text-amber-800">
              <Zap className="h-3 w-3" />
              Redis 缓存命中
            </span>
          )}
          {!isStreaming && (
            <span
              className={`inline-flex items-center gap-1 rounded border px-1.5 py-0.5 text-[11px] font-medium ${
                usedLlm
                  ? "border-brand-200 bg-brand-50 text-brand-700"
                  : "border-emerald-200 bg-emerald-50 text-emerald-800"
              }`}
            >
              <Cpu className="h-3 w-3" />
              {usedLlm ? "DeepSeek 生成" : "0 Token 直出"}
            </span>
          )}
        </div>

        <div className="flex items-center gap-2 font-mono text-[11px] tabular-nums text-slate-500">
          <span className="inline-flex items-center gap-1">
            <Clock className="h-3 w-3" />
            {displayTotal.toFixed(1)} ms
          </span>
        </div>
      </button>

      {(expanded || isStreaming) && (
        <div className="border-t border-slate-200/80 px-3 py-2.5">
          <ol className="space-y-2">
            {steps.map((step, idx) => {
              const barPercent = Math.max(4, Math.min(100, (step.ms / maxMs) * 100));
              return (
                <li
                  key={`${step.node}-${idx}`}
                  className="grid grid-cols-[16px_minmax(0,1fr)_auto] items-center gap-2"
                >
                  <span className="flex h-4 w-4 items-center justify-center rounded-full bg-brand-50 font-mono text-[10px] font-semibold text-brand-700 ring-1 ring-brand-200">
                    {idx + 1}
                  </span>
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5">
                      <span className="font-medium text-slate-800">{step.label}</span>
                      <span className="font-mono text-[10px] text-slate-400">
                        {step.node}
                      </span>
                    </div>
                    <div className="mt-1 h-1 w-full overflow-hidden rounded-full bg-slate-200/80">
                      <div
                        className="h-full rounded-full bg-brand-600/80 transition-all duration-300"
                        style={{ width: `${barPercent}%` }}
                      />
                    </div>
                  </div>
                  <span className="font-mono text-[11px] tabular-nums text-slate-600">
                    {step.ms.toFixed(1)} ms
                  </span>
                </li>
              );
            })}
            {isStreaming && (
              <li className="flex items-center gap-2 text-slate-500">
                <span className="h-2 w-2 animate-pulse rounded-full bg-brand-600" />
                <span>正在流式输出回复...</span>
              </li>
            )}
          </ol>

          {(runId || traceId) && (
            <div className="mt-2.5 flex flex-wrap items-center gap-x-4 gap-y-1 border-t border-slate-200/70 pt-2 font-mono text-[10px] text-slate-400">
              {runId && <span>run_id: {runId}</span>}
              {traceId && <span>trace_id: {traceId}</span>}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
