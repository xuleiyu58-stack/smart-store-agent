import type { Metadata } from "next";
import { TopNav } from "@/components/TopNav";
import "./globals.css";

export const metadata: Metadata = {
  title: "智店通 Smart Store Agent — 门店 AI 智能导购与售后工作台",
  description:
    "面向线下数码零售门店的 AI 智能导购、政策时效硬拦截、LangGraph 人工审批与离线评测工作台",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="zh-CN">
      <body className="min-h-screen bg-surface-canvas font-sans text-slate-900 antialiased">
        <div className="flex min-h-screen flex-col">
          <TopNav />
          <main className="mx-auto w-full max-w-[1360px] flex-1 px-4 py-5 sm:px-6">
            {children}
          </main>
        </div>
      </body>
    </html>
  );
}
