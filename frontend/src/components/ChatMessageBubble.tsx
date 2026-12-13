"use client";

import Link from "next/link";
import { useState } from "react";
import {
  AlertTriangle,
  ArrowRight,
  BookOpen,
  Bot,
  FileWarning,
  ShieldAlert,
  User,
} from "lucide-react";
import type { ChatResponse, ExecutionStep } from "@/lib/types";
import { ExecutionTimeline } from "./ExecutionTimeline";
import { IntentBadge } from "./StatusBadges";

export interface UiChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  createdAt: string;
  isStreaming?: boolean;
  steps?: ExecutionStep[];
  response?: ChatResponse;
}

function renderFormattedLine(line: string, lineKey: number) {
  const tokens = line.split(/(\*\*[^*]+\*\*|`[^`]+`)/g);
  return (
    <span key={lineKey}>
      {tokens.map((tok, i) => {
        if (tok.startsWith("**") && tok.endsWith("**")) {
          return (
            <strong key={i} className="font-semibold text-slate-900">
              {tok.slice(2, -2)}
            </strong>
          );
        }
        if (tok.startsWith("`") && tok.endsWith("`")) {
          return (
            <code
              key={i}
              className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[12px] text-brand-700"
            >
              {tok.slice(1, -1)}
            </code>
          );
        }
        return <span key={i}>{tok}</span>;
      })}
    </span>
  );
}

function FormattedText({ text, streaming }: { text: string; streaming?: boolean }) {
  const lines = text.split("\n");
  return (
    <div className="space-y-1.5 text-[14px] leading-6 text-slate-800">
      {lines.map((line, idx) => {
        const isLast = idx === lines.length - 1;
        if (!line.trim()) {
          return <div key={idx} className="h-1" />;
        }
        if (line.trim().startsWith("- ")) {
          return (
            <div key={idx} className="flex items-start gap-2 pl-1">
              <span className="mt-2 h-1.5 w-1.5 shrink-0 rounded-full bg-brand-600/60" />
              <div>
                {renderFormattedLine(line.trim().slice(2), idx)}
                {isLast && streaming && <span className="typing-cursor" />}
              </div>
            </div>
          );
        }
        return (
          <p key={idx}>
            {renderFormattedLine(line, idx)}
            {isLast && streaming && <span className="typing-cursor" />}
          </p>
        );
      })}
      {!text && streaming && (
        <p className="text-slate-400">
          正在生成回复
          <span className="typing-cursor" />
        </p>
      )}
    </div>
  );
}

export function ChatMessageBubble({ message }: { message: UiChatMessage }) {
  const [selectedCitation, setSelectedCitation] = useState<string | null>(null);

  if (message.role === "user") {
    return (
      <div className="flex justify-end gap-2.5">
        <div className="max-w-[85%] rounded-2xl rounded-tr-sm bg-brand-600 px-4 py-2.5 text-[14px] leading-6 text-white shadow-card sm:max-w-[75%]">
          <p className="whitespace-pre-wrap">{message.content}</p>
        </div>
        <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full border border-slate-200 bg-white text-slate-600">
          <User className="h-4 w-4" />
        </div>
      </div>
    );
  }

  const res = message.response;
  const steps = res?.steps ?? message.steps ?? [];
  const activeCitation = res?.citations.find((c) => c.policy_code === selectedCitation);

  return (
    <div className="flex items-start gap-2.5">
      <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-brand-50 text-brand-700 ring-1 ring-brand-200/80">
        <Bot className="h-4 w-4" />
      </div>

      <div className="min-w-0 flex-1 rounded-2xl rounded-tl-sm border border-slate-200/90 bg-white px-4 py-3.5 shadow-card">
        {/* Top Metadata Row */}
        <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-xs font-semibold text-slate-800">智店通导购 Agent</span>
            {res && <IntentBadge intent={res.intent} />}
            {message.isStreaming && (
              <span className="inline-flex items-center gap-1 rounded-md border border-brand-200 bg-brand-50 px-2 py-0.5 text-[11px] font-medium text-brand-700">
                SSE 流式推送中
              </span>
            )}
          </div>
          <span className="font-mono text-[11px] text-slate-400">{message.createdAt}</span>
        </div>

        {/* Expired Policy Hard-Block Alert */}
        {res && res.expired_policies.length > 0 && (
          <div className="mb-3 rounded-lg border border-rose-200 bg-rose-50/90 px-3 py-2 text-xs text-rose-800">
            <div className="flex items-center gap-1.5 font-semibold">
              <ShieldAlert className="h-3.5 w-3.5 shrink-0 text-rose-600" />
              <span>已触发过期政策代码层硬拦截</span>
            </div>
            <div className="mt-1 space-y-0.5 text-rose-700">
              {res.expired_policies.map((ep) => (
                <div key={ep.policy_code} className="flex flex-wrap items-center gap-1.5">
                  <span className="rounded bg-white px-1.5 py-0.5 font-mono text-[11px] font-semibold text-rose-700 ring-1 ring-rose-200">
                    [{ep.policy_code}]
                  </span>
                  <span>{ep.title}</span>
                  <span className="font-mono text-[11px] text-rose-600">
                    截止日：{ep.expires_at}
                  </span>
                </div>
              ))}
            </div>
          </div>
        )}

        {/* Answer Body */}
        <FormattedText text={message.content} streaming={message.isStreaming} />

        {/* Policy Citations */}
        {res && res.citations.length > 0 && (
          <div className="mt-3 border-t border-slate-100 pt-2.5">
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="inline-flex items-center gap-1 text-[11px] font-medium text-slate-500">
                <BookOpen className="h-3 w-3" />
                政策出处：
              </span>
              {res.citations.map((cit) => {
                const isSelected = selectedCitation === cit.policy_code;
                return (
                  <button
                    key={cit.policy_code}
                    type="button"
                    onClick={() =>
                      setSelectedCitation(isSelected ? null : cit.policy_code)
                    }
                    className={`inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-[11px] font-medium transition-colors ${
                      isSelected
                        ? "border-brand-600 bg-brand-600 text-white"
                        : "border-emerald-200 bg-emerald-50 text-emerald-800 hover:bg-emerald-100"
                    }`}
                  >
                    <span className="font-mono">[{cit.policy_code}]</span>
                    <span className="max-w-[180px] truncate">{cit.title}</span>
                  </button>
                );
              })}
            </div>
            {activeCitation && (
              <div className="mt-2 rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-xs leading-5 text-slate-700">
                <div className="font-medium text-slate-900">
                  [{activeCitation.policy_code}] {activeCitation.title}
                </div>
                <p className="mt-0.5 text-slate-600">{activeCitation.snippet}</p>
              </div>
            )}
          </div>
        )}

        {/* HITL Approval Banner */}
        {res && res.approval_id && (
          <div className="mt-3 flex flex-wrap items-center justify-between gap-2 rounded-lg border border-amber-200 bg-amber-50/90 px-3 py-2.5 text-xs">
            <div className="flex items-start gap-2">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
              <div>
                <div className="font-semibold text-amber-900">
                  LangGraph HITL 暂停待审批 · 单号{" "}
                  <span className="font-mono">{res.approval_id}</span>
                </div>
                <div className="mt-0.5 text-amber-800">
                  当前对话线程已冻结等待店主复核，批准或拒绝后自动恢复状态机。
                </div>
              </div>
            </div>
            <Link
              href="/admin?tab=approvals"
              className="inline-flex items-center gap-1 rounded-md bg-brand-600 px-2.5 py-1.5 text-xs font-medium text-white transition-colors hover:bg-brand-700"
            >
              去运营台审批
              <ArrowRight className="h-3.5 w-3.5" />
            </Link>
          </div>
        )}

        {/* Unanswered Logged Banner */}
        {res && res.unanswered_logged && (
          <div className="mt-3 flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-xs">
            <div className="flex items-center gap-2 text-slate-700">
              <FileWarning className="h-4 w-4 shrink-0 text-amber-600" />
              <span>已自动登记至「未答问题闭环」，店主补录后将同步写入知识库。</span>
            </div>
            <Link
              href="/admin?tab=unanswered"
              className="inline-flex items-center gap-1 font-medium text-brand-600 hover:text-brand-700"
            >
              前往补录
              <ArrowRight className="h-3.5 w-3.5" />
            </Link>
          </div>
        )}

        {/* Collapsible Execution Timeline */}
        <ExecutionTimeline
          steps={steps}
          latencyMs={res?.latency_ms}
          usedLlm={res?.used_llm}
          cacheHit={res?.cache_hit}
          runId={res?.run_id}
          traceId={res?.trace_id}
          isStreaming={message.isStreaming}
        />
      </div>
    </div>
  );
}
