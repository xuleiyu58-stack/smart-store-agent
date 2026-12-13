"use client";

import { useEffect, useRef, useState } from "react";
import {
  AlertCircle,
  CornerDownLeft,
  HelpCircle,
  Plus,
  RotateCcw,
  ShieldCheck,
  Sparkles,
  Square,
  Zap,
} from "lucide-react";
import { setMockMode, streamChat } from "@/lib/api";
import { QUICK_TEST_PROMPTS } from "@/lib/mock";
import type { ChatResponse, ExecutionStep } from "@/lib/types";
import {
  ChatMessageBubble,
  type UiChatMessage,
} from "@/components/ChatMessageBubble";

function createThreadId() {
  return `th_${Math.random().toString(16).slice(2, 8)}${Date.now().toString(16).slice(-4)}`;
}

function formatNowTime() {
  return new Date().toLocaleTimeString("zh-CN", {
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}

const CHIP_TONES: Record<
  "emerald" | "coral" | "brand" | "amber",
  { badge: string; borderHover: string }
> = {
  emerald: {
    badge: "bg-emerald-50 text-emerald-800 border-emerald-200",
    borderHover: "hover:border-emerald-300",
  },
  coral: {
    badge: "bg-rose-50 text-rose-700 border-rose-200",
    borderHover: "hover:border-rose-300",
  },
  brand: {
    badge: "bg-brand-50 text-brand-700 border-brand-200",
    borderHover: "hover:border-brand-300",
  },
  amber: {
    badge: "bg-amber-50 text-amber-800 border-amber-200",
    borderHover: "hover:border-amber-300",
  },
};

export default function ChatPage() {
  const [threadId, setThreadId] = useState<string>("");
  const [messages, setMessages] = useState<UiChatMessage[]>([]);
  const [input, setInput] = useState("");
  const [isStreaming, setIsStreaming] = useState(false);
  const [errorBanner, setErrorBanner] = useState<string | null>(null);

  const abortRef = useRef<AbortController | null>(null);
  const scrollEndRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    setThreadId(createThreadId());
  }, []);

  useEffect(() => {
    scrollEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  useEffect(() => {
    return () => {
      abortRef.current?.abort();
    };
  }, []);

  const handleStop = () => {
    abortRef.current?.abort();
    abortRef.current = null;
    setIsStreaming(false);
    setMessages((prev) =>
      prev.map((m) => (m.isStreaming ? { ...m, isStreaming: false } : m))
    );
  };

  const handleResetSession = () => {
    handleStop();
    setMessages([]);
    setThreadId(createThreadId());
    setErrorBanner(null);
  };

  const handleSend = async (overrideQuestion?: string) => {
    const question = (overrideQuestion ?? input).trim();
    if (!question || isStreaming) return;

    setErrorBanner(null);
    if (!overrideQuestion) setInput("");

    const userMsg: UiChatMessage = {
      id: `u_${Date.now()}`,
      role: "user",
      content: question,
      createdAt: formatNowTime(),
    };

    const assistantId = `a_${Date.now() + 1}`;
    const assistantPlaceholder: UiChatMessage = {
      id: assistantId,
      role: "assistant",
      content: "",
      createdAt: formatNowTime(),
      isStreaming: true,
      steps: [],
    };

    setMessages((prev) => [...prev, userMsg, assistantPlaceholder]);
    setIsStreaming(true);

    const controller = new AbortController();
    abortRef.current = controller;

    const activeThreadId = threadId || createThreadId();
    if (!threadId) setThreadId(activeThreadId);

    await streamChat(
      {
        question,
        thread_id: activeThreadId,
        client_id: "web-user-1",
      },
      {
        onNode: (step: ExecutionStep) => {
          setMessages((prev) =>
            prev.map((m) =>
              m.id === assistantId
                ? { ...m, steps: [...(m.steps ?? []), step] }
                : m
            )
          );
        },
        onToken: (delta: string) => {
          setMessages((prev) =>
            prev.map((m) =>
              m.id === assistantId ? { ...m, content: m.content + delta } : m
            )
          );
        },
        onDone: (response: ChatResponse) => {
          if (response.thread_id) setThreadId(response.thread_id);
          setMessages((prev) =>
            prev.map((m) =>
              m.id === assistantId
                ? {
                    ...m,
                    content: response.answer || m.content,
                    isStreaming: false,
                    steps: response.steps,
                    response,
                  }
                : m
            )
          );
          setIsStreaming(false);
          abortRef.current = null;
        },
        onError: (err: Error) => {
          setErrorBanner(err.message);
          setMessages((prev) =>
            prev.filter((m) => !(m.id === assistantId && !m.content))
          );
          setIsStreaming(false);
          abortRef.current = null;
        },
      },
      controller.signal
    );
  };

  return (
    <div className="grid grid-cols-1 gap-5 lg:grid-cols-[300px_minmax(0,1fr)]">
      {/* Left Sidebar: Quick Test Scenarios & Session Telemetry */}
      <aside className="flex flex-col gap-4">
        <section className="rounded-xl border border-slate-200/90 bg-white p-4 shadow-card">
          <div className="flex items-center justify-between">
            <h2 className="text-[13px] font-semibold text-slate-900">
              5 大工程亮点快捷测试
            </h2>
            <span className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[10px] text-slate-500">
              一键触发
            </span>
          </div>
          <p className="mt-1 text-xs leading-5 text-slate-500">
            点击下方预设问题，直接验证 SSE 流式输出、过期硬拦截、实时查库与人工审批断点。
          </p>

          <div className="mt-3 flex gap-2 overflow-x-auto pb-1 lg:flex-col lg:overflow-visible lg:pb-0">
            {QUICK_TEST_PROMPTS.map((item) => {
              const tone = CHIP_TONES[item.tone];
              return (
                <button
                  key={item.prompt}
                  type="button"
                  disabled={isStreaming}
                  onClick={() => handleSend(item.prompt)}
                  className={`group flex min-w-[215px] shrink-0 flex-col rounded-lg border border-slate-200/90 bg-surface-canvas/70 px-3 py-2.5 text-left transition-all hover:bg-white hover:shadow-card disabled:cursor-not-allowed disabled:opacity-50 lg:min-w-0 ${tone.borderHover}`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs font-semibold text-slate-800 group-hover:text-brand-600">
                      {item.label}
                    </span>
                    <span
                      className={`rounded border px-1.5 py-0.5 text-[10px] font-medium ${tone.badge}`}
                    >
                      {item.tag}
                    </span>
                  </div>
                  <span className="mt-1 line-clamp-1 text-[12px] text-slate-500">
                    {item.prompt}
                  </span>
                </button>
              );
            })}

            {/* Extra Out-of-KB test chip */}
            <button
              type="button"
              disabled={isStreaming}
              onClick={() => handleSend("店里能办联通千兆宽带和免费贴 UV 膜吗？")}
              className="group flex min-w-[215px] shrink-0 flex-col rounded-lg border border-dashed border-slate-300 bg-white px-3 py-2 text-left transition-all hover:border-brand-300 hover:bg-brand-50/30 disabled:cursor-not-allowed disabled:opacity-50 lg:min-w-0"
            >
              <div className="flex items-center justify-between gap-2">
                <span className="inline-flex items-center gap-1 text-xs font-medium text-slate-700 group-hover:text-brand-600">
                  <HelpCircle className="h-3.5 w-3.5 text-slate-400" />
                  库外问题拒答测试
                </span>
                <span className="rounded border border-slate-200 bg-slate-100 px-1.5 py-0.5 text-[10px] font-medium text-slate-600">
                  未答入库
                </span>
              </div>
              <span className="mt-1 line-clamp-1 text-[12px] text-slate-500">
                店里能办联通千兆宽带和免费贴 UV 膜吗？
              </span>
            </button>
          </div>
        </section>

        {/* Session Context Panel */}
        <section className="hidden rounded-xl border border-slate-200/90 bg-white p-4 shadow-card lg:block">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-slate-800">当前会话上下文</span>
            <button
              type="button"
              onClick={handleResetSession}
              className="inline-flex items-center gap-1 rounded-md border border-slate-200 px-2 py-1 text-[11px] font-medium text-slate-600 transition-colors hover:bg-slate-50 hover:text-slate-900"
            >
              <Plus className="h-3 w-3" />
              新会话
            </button>
          </div>
          <dl className="mt-3 space-y-2 text-xs">
            <div className="flex items-center justify-between">
              <dt className="text-slate-500">Thread ID</dt>
              <dd className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[11px] text-slate-700">
                {threadId || "初始化中..."}
              </dd>
            </div>
            <div className="flex items-center justify-between">
              <dt className="text-slate-500">对话轮次</dt>
              <dd className="font-mono tabular-nums text-slate-800">
                {Math.floor(messages.length / 2)} 轮
              </dd>
            </div>
            <div className="flex items-center justify-between">
              <dt className="text-slate-500">传输协议</dt>
              <dd className="font-mono text-[11px] text-emerald-700">
                POST /chat/stream (SSE)
              </dd>
            </div>
          </dl>
          <div className="mt-3 flex items-start gap-2 rounded-lg bg-slate-50 p-2.5 text-[11px] leading-4 text-slate-600">
            <Zap className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-500" />
            <span>
              提示：连续点击两次「国补立减政策」，第二次将演示 Redis 热点问答缓存 0 Token 秒回。
            </span>
          </div>
        </section>
      </aside>

      {/* Main Chat Workbench */}
      <section className="flex h-[calc(100vh-8.5rem)] min-h-[540px] flex-col overflow-hidden rounded-xl border border-slate-200/90 bg-white shadow-card">
        {/* Chat Header */}
        <div className="flex items-center justify-between border-b border-slate-200/80 px-4 py-3 sm:px-5">
          <div className="min-w-0">
            <div className="flex items-center gap-2">
              <h1 className="truncate text-[15px] font-semibold text-slate-900">
                顾客智能导购与售后对话
              </h1>
              <span className="hidden items-center gap-1 rounded-full border border-emerald-200 bg-emerald-50 px-2 py-0.5 text-[11px] font-medium text-emerald-800 sm:inline-flex">
                <ShieldCheck className="h-3 w-3" />
                安全边界与时效拦截已启用
              </span>
            </div>
            <p className="mt-0.5 text-xs text-slate-500">
              实时追踪 LangGraph 路由节点、毫秒耗时、政策原文引用与缓存命中状态
            </p>
          </div>
          <button
            type="button"
            onClick={handleResetSession}
            title="清空当前会话"
            className="inline-flex shrink-0 items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-600 transition-colors hover:bg-slate-50 hover:text-slate-900"
          >
            <RotateCcw className="h-3.5 w-3.5" />
            <span className="hidden sm:inline">清空会话</span>
          </button>
        </div>

        {/* Error Banner */}
        {errorBanner && (
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-rose-200 bg-rose-50 px-4 py-2.5 text-xs text-rose-800">
            <div className="flex items-center gap-2">
              <AlertCircle className="h-4 w-4 shrink-0 text-rose-600" />
              <span>{errorBanner}</span>
            </div>
            <button
              type="button"
              onClick={() => {
                setMockMode(true);
                setErrorBanner(null);
              }}
              className="rounded-md bg-white px-2.5 py-1 font-medium text-brand-700 ring-1 ring-rose-200 hover:bg-rose-50"
            >
              切回 Mock 模式继续预览
            </button>
          </div>
        )}

        {/* Message List */}
        <div className="flex-1 overflow-y-auto bg-surface-canvas/55 px-4 py-5 sm:px-6">
          {messages.length === 0 ? (
            <div className="mx-auto flex h-full max-w-xl flex-col items-center justify-center text-center">
              <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-brand-50 text-brand-600 ring-1 ring-brand-200/80">
                <Sparkles className="h-5 w-5" />
              </div>
              <h2 className="mt-4 text-base font-semibold text-slate-900">
                智店通门店导购与售后助手已就绪
              </h2>
              <p className="mt-1.5 max-w-md text-xs leading-5 text-slate-500">
                支持查询门店在售机型实时库存与国补到手价、核验政策原文与有效期，以及提交需店主审批的售后退换货申请。
              </p>

              <div className="mt-6 grid w-full grid-cols-1 gap-2.5 text-left sm:grid-cols-2">
                {QUICK_TEST_PROMPTS.slice(0, 4).map((item) => (
                  <button
                    key={item.prompt}
                    type="button"
                    onClick={() => handleSend(item.prompt)}
                    className="rounded-lg border border-slate-200/90 bg-white px-3.5 py-2.5 transition-all hover:border-brand-300 hover:shadow-card"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-xs font-semibold text-slate-800">
                        {item.label}
                      </span>
                      <span className="font-mono text-[10px] text-slate-400">
                        {item.tag}
                      </span>
                    </div>
                    <p className="mt-1 text-xs text-slate-500">{item.prompt}</p>
                  </button>
                ))}
              </div>
            </div>
          ) : (
            <div className="mx-auto max-w-3xl space-y-5">
              {messages.map((msg) => (
                <ChatMessageBubble key={msg.id} message={msg} />
              ))}
              <div ref={scrollEndRef} />
            </div>
          )}
        </div>

        {/* Input Composer */}
        <div className="border-t border-slate-200/80 bg-white px-4 py-3 sm:px-5">
          <form
            onSubmit={(e) => {
              e.preventDefault();
              handleSend();
            }}
            className="mx-auto flex max-w-3xl items-end gap-2.5"
          >
            <div className="relative flex-1">
              <textarea
                rows={1}
                value={input}
                onChange={(e) => setInput(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !e.shiftKey) {
                    e.preventDefault();
                    handleSend();
                  }
                }}
                placeholder="输入顾客咨询问题，例如：小米15 Pro 还有现货吗，多少钱？"
                disabled={isStreaming}
                className="block max-h-32 min-h-[42px] w-full resize-none rounded-lg border border-slate-300/90 bg-white px-3.5 py-2.5 text-[14px] text-slate-900 placeholder:text-slate-400 focus:border-brand-600 focus:outline-none focus:ring-2 focus:ring-brand-600/15 disabled:bg-slate-50"
              />
            </div>

            {isStreaming ? (
              <button
                type="button"
                onClick={handleStop}
                className="inline-flex h-[42px] shrink-0 items-center gap-1.5 rounded-lg border border-rose-200 bg-rose-50 px-4 text-xs font-semibold text-rose-700 transition-colors hover:bg-rose-100"
              >
                <Square className="h-3.5 w-3.5 fill-current" />
                停止
              </button>
            ) : (
              <button
                type="submit"
                disabled={!input.trim()}
                className="inline-flex h-[42px] shrink-0 items-center gap-1.5 rounded-lg bg-brand-600 px-4 text-xs font-semibold text-white shadow-card transition-colors hover:bg-brand-700 disabled:cursor-not-allowed disabled:bg-slate-300"
              >
                <span>发送</span>
                <CornerDownLeft className="h-3.5 w-3.5" />
              </button>
            )}
          </form>
        </div>
      </section>
    </div>
  );
}
