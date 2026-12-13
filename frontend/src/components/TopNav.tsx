"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import {
  Activity,
  MessageSquareText,
  ShieldCheck,
  Store,
  Database,
  Radio,
} from "lucide-react";
import { getHealth, isMockMode, setMockMode, subscribeMockMode } from "@/lib/api";

const NAV_ITEMS = [
  { href: "/chat", label: "智能导购", icon: MessageSquareText },
  { href: "/admin", label: "运营审批", icon: ShieldCheck },
  { href: "/eval", label: "评测观测", icon: Activity },
];

export function TopNav() {
  const pathname = usePathname();
  const [useMock, setUseMock] = useState<boolean>(true);
  const [mounted, setMounted] = useState(false);
  const [backendOnline, setBackendOnline] = useState<boolean | null>(null);

  useEffect(() => {
    setMounted(true);
    setUseMock(isMockMode());
    return subscribeMockMode((next) => setUseMock(next));
  }, []);

  useEffect(() => {
    if (!mounted) return;
    let active = true;
    getHealth()
      .then((res) => {
        if (active) setBackendOnline(res.status === "ok");
      })
      .catch(() => {
        if (active) setBackendOnline(false);
      });
    return () => {
      active = false;
    };
  }, [useMock, mounted]);

  const handleToggleMock = () => {
    setMockMode(!useMock);
  };

  return (
    <header className="sticky top-0 z-30 border-b border-slate-200/90 bg-white/95 backdrop-blur-sm">
      <div className="mx-auto flex h-14 max-w-[1360px] items-center justify-between gap-3 px-4 sm:px-6">
        {/* Brand */}
        <Link
          href="/chat"
          className="flex shrink-0 items-center gap-2.5 text-slate-900 transition-opacity hover:opacity-90"
        >
          <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-brand-600 text-white shadow-sm">
            <Store className="h-4 w-4" />
          </span>
          <div className="flex flex-col leading-none">
            <span className="text-[14px] font-semibold tracking-tight text-slate-900">
              智店通
            </span>
            <span className="mt-0.5 hidden font-mono text-[10px] tracking-wide text-slate-500 sm:inline">
              Smart Store Agent
            </span>
          </div>
        </Link>

        {/* Primary Tabs */}
        <nav
          aria-label="主导航"
          className="flex items-center gap-1 rounded-lg bg-slate-100/80 p-1"
        >
          {NAV_ITEMS.map(({ href, label, icon: Icon }) => {
            const active = pathname === href || pathname?.startsWith(`${href}/`);
            return (
              <Link
                key={href}
                href={href}
                className={`flex items-center gap-1.5 rounded-md px-2.5 py-1.5 text-[13px] font-medium transition-all sm:px-3.5 ${
                  active
                    ? "bg-white text-brand-600 shadow-card"
                    : "text-slate-600 hover:text-slate-900"
                }`}
              >
                <Icon className="h-3.5 w-3.5 shrink-0" />
                <span className="whitespace-nowrap">{label}</span>
              </Link>
            );
          })}
        </nav>

        {/* Mock / Live Toggle */}
        <div className="flex shrink-0 items-center gap-2">
          <button
            type="button"
            onClick={handleToggleMock}
            title={
              useMock
                ? "当前为前端 Mock 演示数据，点击切换直连 http://127.0.0.1:8000"
                : "当前直连 FastAPI 后端，点击切回前端 Mock 演示数据"
            }
            className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-medium transition-colors ${
              mounted && useMock
                ? "border-amber-200 bg-amber-50 text-amber-800 hover:bg-amber-100/80"
                : "border-emerald-200 bg-emerald-50 text-emerald-800 hover:bg-emerald-100/80"
            }`}
          >
            {mounted && useMock ? (
              <>
                <Database className="h-3 w-3" />
                <span className="hidden sm:inline">Mock 预览</span>
                <span className="sm:hidden">Mock</span>
              </>
            ) : (
              <>
                <Radio className="h-3 w-3" />
                <span className="hidden sm:inline">实时后端</span>
                <span className="sm:hidden">Live</span>
              </>
            )}
            <span
              className={`h-1.5 w-1.5 rounded-full ${
                backendOnline === false
                  ? "bg-rose-500"
                  : mounted && useMock
                    ? "bg-amber-500"
                    : "bg-emerald-500"
              }`}
            />
          </button>
        </div>
      </div>
    </header>
  );
}
