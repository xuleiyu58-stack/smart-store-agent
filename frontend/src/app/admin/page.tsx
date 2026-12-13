"use client";

import { Suspense, useCallback, useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import {
  AlertCircle,
  BookOpenText,
  CheckCircle2,
  Edit3,
  FileQuestion,
  Package,
  Plus,
  RefreshCw,
  Save,
  ShieldCheck,
  X,
} from "lucide-react";
import {
  createPolicy,
  createProduct,
  decideApproval,
  getApprovals,
  getPolicies,
  getProducts,
  getUnanswered,
  resolveUnanswered,
  setMockMode,
  subscribeMockMode,
  updateProduct,
} from "@/lib/api";
import { calculateSubsidyPrice } from "@/lib/mock";
import type {
  ApprovalDecisionResponse,
  ApprovalItem,
  PolicyItem,
  ProductItem,
  UnansweredQuestionItem,
} from "@/lib/types";
import { ApprovalCard } from "@/components/ApprovalCard";
import { PolicyStatusBadge } from "@/components/StatusBadges";

type AdminTab = "approvals" | "unanswered" | "products" | "policies";

function AdminConsoleInner() {
  const searchParams = useSearchParams();
  const initialTab = (searchParams.get("tab") as AdminTab) || "approvals";
  const [activeTab, setActiveTab] = useState<AdminTab>(
    ["approvals", "unanswered", "products", "policies"].includes(initialTab)
      ? initialTab
      : "approvals"
  );

  const [approvals, setApprovals] = useState<ApprovalItem[]>([]);
  const [unanswered, setUnanswered] = useState<UnansweredQuestionItem[]>([]);
  const [products, setProducts] = useState<ProductItem[]>([]);
  const [policies, setPolicies] = useState<PolicyItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [toast, setToast] = useState<string | null>(null);

  // Filters
  const [approvalFilter, setApprovalFilter] = useState<"all" | "pending" | "done">("all");
  const [unansweredFilter, setUnansweredFilter] = useState<"open" | "all">("open");

  // Unanswered resolve drafts keyed by id
  const [resolveDrafts, setResolveDrafts] = useState<
    Record<number, { title: string; answer: string; expires_at: string }>
  >({});
  const [resolvingId, setResolvingId] = useState<number | null>(null);

  // Product inline edit & create
  const [editingProductId, setEditingProductId] = useState<number | null>(null);
  const [editProductDraft, setEditProductDraft] = useState<{
    price: string;
    stock: string;
    subsidy_eligible: boolean;
  }>({ price: "", stock: "", subsidy_eligible: true });
  const [showNewProduct, setShowNewProduct] = useState(false);
  const [newProduct, setNewProduct] = useState({
    sku_code: "",
    name: "",
    brand: "小米",
    spec: "",
    price: "",
    stock: "5",
    subsidy_eligible: true,
  });

  // Policy create
  const [showNewPolicy, setShowNewPolicy] = useState(false);
  const [newPolicy, setNewPolicy] = useState({
    policy_code: "",
    title: "",
    content: "",
    effective_from: new Date().toISOString().slice(0, 10),
    expires_at: "",
  });

  const showToast = useCallback((msg: string) => {
    setToast(msg);
    setTimeout(() => {
      setToast((curr) => (curr === msg ? null : curr));
    }, 4000);
  }, []);

  const loadAll = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [apprRes, unansRes, prodRes, polRes] = await Promise.all([
        getApprovals(),
        getUnanswered(),
        getProducts(),
        getPolicies(),
      ]);
      setApprovals(apprRes.items);
      setUnanswered(unansRes.items);
      setProducts(prodRes.items);
      setPolicies(polRes.items);
    } catch (err) {
      setError(err instanceof Error ? err.message : "加载运营数据失败");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadAll();
    return subscribeMockMode(() => {
      loadAll();
    });
  }, [loadAll]);

  useEffect(() => {
    const tabParam = searchParams.get("tab") as AdminTab | null;
    if (tabParam && ["approvals", "unanswered", "products", "policies"].includes(tabParam)) {
      setActiveTab(tabParam);
    }
  }, [searchParams]);

  const handleDecideApproval = async (
    approvalId: string,
    approved: boolean,
    reviewerNote: string
  ): Promise<ApprovalDecisionResponse> => {
    const res = await decideApproval(approvalId, {
      approved,
      reviewer_note: reviewerNote || null,
    });
    setApprovals((prev) =>
      prev.map((a) =>
        a.approval_id === approvalId
          ? {
              ...a,
              status: res.status,
              reviewer_note: reviewerNote || a.reviewer_note || (approved ? "同意办理" : "已拒绝"),
              decided_at: res.decided_at,
            }
          : a
      )
    );
    showToast(
      `审批单 ${approvalId} 已${approved ? "批准" : "拒绝"}，LangGraph 状态机已恢复执行`
    );
    return res;
  };

  const handleResolveUnanswered = async (item: UnansweredQuestionItem) => {
    const draft = resolveDrafts[item.id] ?? {
      title: item.question.slice(0, 18),
      answer: "",
      expires_at: "",
    };
    if (!draft.title.trim() || !draft.answer.trim()) {
      setError("请填写政策标题与标准答案后再保存入库");
      return;
    }
    setResolvingId(item.id);
    setError(null);
    try {
      const res = await resolveUnanswered(item.id, {
        title: draft.title.trim(),
        answer: draft.answer.trim(),
        expires_at: draft.expires_at.trim() || null,
      });
      await loadAll();
      showToast(`已补录并写入政策库 [${res.policy_code}]，向量检索索引已同步刷新`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "补录保存失败");
    } finally {
      setResolvingId(null);
    }
  };

  const handleStartEditProduct = (p: ProductItem) => {
    setEditingProductId(p.id);
    setEditProductDraft({
      price: String(p.price),
      stock: String(p.stock),
      subsidy_eligible: p.subsidy_eligible,
    });
  };

  const handleSaveProduct = async (id: number) => {
    const priceNum = Number(editProductDraft.price);
    const stockNum = Number(editProductDraft.stock);
    if (Number.isNaN(priceNum) || priceNum <= 0 || Number.isNaN(stockNum) || stockNum < 0) {
      setError("请输入合法的价格（>0）和库存数（>=0）");
      return;
    }
    setError(null);
    try {
      const updated = await updateProduct(id, {
        price: priceNum,
        stock: stockNum,
        subsidy_eligible: editProductDraft.subsidy_eligible,
      });
      setProducts((prev) => prev.map((p) => (p.id === id ? updated : p)));
      setEditingProductId(null);
      showToast(`已更新 ${updated.name}（¥${updated.price} · 库存 ${updated.stock} 台）`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "更新商品失败");
    }
  };

  const handleCreateProduct = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    try {
      const created = await createProduct({
        sku_code: newProduct.sku_code,
        name: newProduct.name,
        brand: newProduct.brand,
        spec: newProduct.spec,
        price: Number(newProduct.price),
        stock: Number(newProduct.stock),
        subsidy_eligible: newProduct.subsidy_eligible,
      });
      setProducts((prev) => [created, ...prev]);
      setShowNewProduct(false);
      setNewProduct({
        sku_code: "",
        name: "",
        brand: "小米",
        spec: "",
        price: "",
        stock: "5",
        subsidy_eligible: true,
      });
      showToast(`新增商品 ${created.name}（${created.sku_code}）成功`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "新增商品失败");
    }
  };

  const handleCreatePolicy = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    try {
      const created = await createPolicy({
        policy_code: newPolicy.policy_code.trim() || undefined,
        title: newPolicy.title,
        content: newPolicy.content,
        effective_from: newPolicy.effective_from,
        expires_at: newPolicy.expires_at.trim() || null,
        is_active: true,
      });
      setPolicies((prev) => [created, ...prev]);
      setShowNewPolicy(false);
      setNewPolicy({
        policy_code: "",
        title: "",
        content: "",
        effective_from: new Date().toISOString().slice(0, 10),
        expires_at: "",
      });
      showToast(`政策 [${created.policy_code}] 已入库并重建检索索引`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "新增政策失败");
    }
  };

  const pendingApprovalsCount = approvals.filter((a) => a.status === "pending").length;
  const openUnansweredCount = unanswered.filter((u) => u.status === "open").length;
  const expiredPoliciesCount = policies.filter((p) => p.is_expired).length;

  const filteredApprovals = approvals.filter((a) => {
    if (approvalFilter === "pending") return a.status === "pending";
    if (approvalFilter === "done") return a.status !== "pending";
    return true;
  });

  const filteredUnanswered = unanswered.filter((u) =>
    unansweredFilter === "open" ? u.status === "open" : true
  );

  const tabs: Array<{
    key: AdminTab;
    label: string;
    icon: typeof ShieldCheck;
    badge?: number;
    badgeTone?: "amber" | "slate";
  }> = [
    {
      key: "approvals",
      label: "待审批售后",
      icon: ShieldCheck,
      badge: pendingApprovalsCount,
      badgeTone: "amber",
    },
    {
      key: "unanswered",
      label: "未答问题闭环",
      icon: FileQuestion,
      badge: openUnansweredCount,
      badgeTone: "amber",
    },
    {
      key: "products",
      label: "商品库存表",
      icon: Package,
      badge: products.length,
      badgeTone: "slate",
    },
    {
      key: "policies",
      label: "政策文档库",
      icon: BookOpenText,
      badge: policies.length,
      badgeTone: "slate",
    },
  ];

  return (
    <div className="space-y-5">
      {/* Page Header */}
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-lg font-semibold tracking-tight text-slate-900">
            店主运营与人工审批工作台
          </h1>
          <p className="mt-0.5 text-xs text-slate-500">
            处理 LangGraph 暂停的售后审批单、补录库外未答问题回灌知识库，并维护商品库存与政策有效期
          </p>
        </div>

        <button
          type="button"
          onClick={loadAll}
          disabled={loading}
          className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 shadow-card transition-colors hover:bg-slate-50 disabled:opacity-50"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
          刷新数据
        </button>
      </div>

      {/* Toast & Error Alerts */}
      {toast && (
        <div className="flex items-center justify-between gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-xs font-medium text-emerald-900">
          <div className="flex items-center gap-2">
            <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600" />
            <span>{toast}</span>
          </div>
          <button type="button" onClick={() => setToast(null)} className="text-emerald-700">
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      )}

      {error && (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs text-rose-800">
          <div className="flex items-center gap-2">
            <AlertCircle className="h-4 w-4 shrink-0 text-rose-600" />
            <span>{error}</span>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => setMockMode(true)}
              className="rounded bg-white px-2.5 py-1 font-medium text-brand-700 ring-1 ring-rose-200"
            >
              切回 Mock 模式
            </button>
            <button type="button" onClick={() => setError(null)} className="text-rose-600">
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
        </div>
      )}

      {/* 4 Concise Tabs */}
      <div className="flex gap-1.5 overflow-x-auto border-b border-slate-200 pb-px">
        {tabs.map(({ key, label, icon: Icon, badge, badgeTone }) => {
          const active = activeTab === key;
          return (
            <button
              key={key}
              type="button"
              onClick={() => setActiveTab(key)}
              className={`relative flex shrink-0 items-center gap-2 border-b-2 px-4 py-2.5 text-[13px] font-medium transition-colors ${
                active
                  ? "border-brand-600 text-brand-600"
                  : "border-transparent text-slate-600 hover:text-slate-900"
              }`}
            >
              <Icon className="h-4 w-4" />
              <span>{label}</span>
              {typeof badge === "number" && (
                <span
                  className={`rounded-full px-1.5 py-0.5 font-mono text-[10px] font-semibold tabular-nums ${
                    badge > 0 && badgeTone === "amber"
                      ? "bg-amber-100 text-amber-800"
                      : "bg-slate-100 text-slate-600"
                  }`}
                >
                  {badge}
                </span>
              )}
            </button>
          );
        })}
      </div>

      {/* Tab 1: Approvals */}
      {activeTab === "approvals" && (
        <section className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-1.5 rounded-lg bg-slate-100/90 p-1 text-xs">
              {[
                { key: "all", label: `全部 (${approvals.length})` },
                { key: "pending", label: `待审批 (${pendingApprovalsCount})` },
                { key: "done", label: `已处理 (${approvals.length - pendingApprovalsCount})` },
              ].map((opt) => (
                <button
                  key={opt.key}
                  type="button"
                  onClick={() => setApprovalFilter(opt.key as "all" | "pending" | "done")}
                  className={`rounded-md px-3 py-1 font-medium transition-colors ${
                    approvalFilter === opt.key
                      ? "bg-white text-slate-900 shadow-card"
                      : "text-slate-600 hover:text-slate-900"
                  }`}
                >
                  {opt.label}
                </button>
              ))}
            </div>
            <span className="text-xs text-slate-500">
              在 /chat 发起退货申请（如 SO-1001）后，此处会实时出现对应待审批单
            </span>
          </div>

          {filteredApprovals.length === 0 ? (
            <div className="rounded-xl border border-dashed border-slate-300 bg-white py-12 text-center text-xs text-slate-500">
              当前筛选条件下暂无售后审批记录
            </div>
          ) : (
            <div className="grid grid-cols-1 gap-3.5">
              {filteredApprovals.map((item) => (
                <ApprovalCard
                  key={item.approval_id}
                  item={item}
                  onDecide={handleDecideApproval}
                />
              ))}
            </div>
          )}
        </section>
      )}

      {/* Tab 2: Unanswered Questions */}
      {activeTab === "unanswered" && (
        <section className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-1.5 rounded-lg bg-slate-100/90 p-1 text-xs">
              <button
                type="button"
                onClick={() => setUnansweredFilter("open")}
                className={`rounded-md px-3 py-1 font-medium ${
                  unansweredFilter === "open"
                    ? "bg-white text-slate-900 shadow-card"
                    : "text-slate-600"
                }`}
              >
                待补录 ({openUnansweredCount})
              </button>
              <button
                type="button"
                onClick={() => setUnansweredFilter("all")}
                className={`rounded-md px-3 py-1 font-medium ${
                  unansweredFilter === "all"
                    ? "bg-white text-slate-900 shadow-card"
                    : "text-slate-600"
                }`}
              >
                全部 ({unanswered.length})
              </button>
            </div>
            <span className="text-xs text-slate-500">
              保存并入库后将自动生成新政策编号（POL-XX）并刷新知识库索引
            </span>
          </div>

          {filteredUnanswered.length === 0 ? (
            <div className="rounded-xl border border-dashed border-slate-300 bg-white py-12 text-center text-xs text-slate-500">
              暂无待补录的库外问题
            </div>
          ) : (
            <div className="space-y-3.5">
              {filteredUnanswered.map((item) => {
                const draft = resolveDrafts[item.id] ?? {
                  title: item.question.replace(/[？?]/g, "").slice(0, 18),
                  answer: "",
                  expires_at: "",
                };
                return (
                  <article
                    key={item.id}
                    className="rounded-xl border border-slate-200/90 bg-white p-4 shadow-card"
                  >
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <div className="flex flex-wrap items-center gap-2">
                        <span
                          className={`rounded-md border px-2 py-0.5 text-[11px] font-medium ${
                            item.status === "open"
                              ? "border-amber-200 bg-amber-50 text-amber-800"
                              : "border-emerald-200 bg-emerald-50 text-emerald-800"
                          }`}
                        >
                          {item.status === "open" ? "待补录" : "已入库"}
                        </span>
                        <h3 className="text-sm font-semibold text-slate-900">
                          {item.question}
                        </h3>
                      </div>
                      <div className="flex items-center gap-3 font-mono text-[11px] text-slate-400">
                        {item.top_score !== null && (
                          <span className="rounded bg-slate-100 px-1.5 py-0.5 text-slate-600">
                            最高相似度 {item.top_score.toFixed(2)}
                          </span>
                        )}
                        <span>{item.thread_id}</span>
                      </div>
                    </div>

                    {item.status === "open" ? (
                      <div className="mt-3.5 space-y-2.5 border-t border-slate-100 pt-3">
                        <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-[1fr_180px]">
                          <div>
                            <label className="mb-1 block text-[11px] font-medium text-slate-600">
                              入库政策标题
                            </label>
                            <input
                              type="text"
                              value={draft.title}
                              onChange={(e) =>
                                setResolveDrafts((prev) => ({
                                  ...prev,
                                  [item.id]: { ...draft, title: e.target.value },
                                }))
                              }
                              className="w-full rounded-lg border border-slate-300/90 px-3 py-1.5 text-xs text-slate-900 focus:border-brand-600 focus:outline-none focus:ring-2 focus:ring-brand-600/15"
                            />
                          </div>
                          <div>
                            <label className="mb-1 block text-[11px] font-medium text-slate-600">
                              截止日期（选填）
                            </label>
                            <input
                              type="date"
                              value={draft.expires_at}
                              onChange={(e) =>
                                setResolveDrafts((prev) => ({
                                  ...prev,
                                  [item.id]: { ...draft, expires_at: e.target.value },
                                }))
                              }
                              className="w-full rounded-lg border border-slate-300/90 px-3 py-1.5 text-xs text-slate-900 focus:border-brand-600 focus:outline-none"
                            />
                          </div>
                        </div>

                        <div>
                          <label className="mb-1 block text-[11px] font-medium text-slate-600">
                            门店标准回复内容
                          </label>
                          <textarea
                            rows={2}
                            value={draft.answer}
                            onChange={(e) =>
                              setResolveDrafts((prev) => ({
                                ...prev,
                                [item.id]: { ...draft, answer: e.target.value },
                              }))
                            }
                            placeholder="填写准确口径，例如：外地购买的小米手机支持到店贴原厂高清膜（免费）或 UV 固化膜（收取 39 元材料费）。"
                            className="w-full rounded-lg border border-slate-300/90 px-3 py-2 text-xs text-slate-900 placeholder:text-slate-400 focus:border-brand-600 focus:outline-none focus:ring-2 focus:ring-brand-600/15"
                          />
                        </div>

                        <div className="flex justify-end">
                          <button
                            type="button"
                            disabled={resolvingId === item.id}
                            onClick={() => handleResolveUnanswered(item)}
                            className="inline-flex items-center gap-1.5 rounded-lg bg-brand-600 px-3.5 py-2 text-xs font-semibold text-white transition-colors hover:bg-brand-700 disabled:opacity-50"
                          >
                            <Save className="h-3.5 w-3.5" />
                            {resolvingId === item.id ? "入库并刷新索引中..." : "保存并入库"}
                          </button>
                        </div>
                      </div>
                    ) : (
                      <div className="mt-3 rounded-lg border border-emerald-200/80 bg-emerald-50/60 px-3 py-2 text-xs text-slate-700">
                        <div className="flex items-center gap-2 font-medium text-emerald-900">
                          {item.resolved_policy_code && (
                            <span className="rounded bg-white px-1.5 py-0.5 font-mono text-[11px] ring-1 ring-emerald-200">
                              [{item.resolved_policy_code}]
                            </span>
                          )}
                          <span>已入库标准答案</span>
                        </div>
                        <p className="mt-1 leading-5 text-slate-700">{item.resolved_answer}</p>
                      </div>
                    )}
                  </article>
                );
              })}
            </div>
          )}
        </section>
      )}

      {/* Tab 3: Products Inventory */}
      {activeTab === "products" && (
        <section className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <p className="text-xs text-slate-500">
              修改价格或库存后，/chat 对话页实时查库立即同步最新结果
            </p>
            <button
              type="button"
              onClick={() => setShowNewProduct((v) => !v)}
              className="inline-flex items-center gap-1.5 rounded-lg bg-brand-600 px-3.5 py-1.5 text-xs font-semibold text-white shadow-card hover:bg-brand-700"
            >
              <Plus className="h-3.5 w-3.5" />
              新增商品 SKU
            </button>
          </div>

          {showNewProduct && (
            <form
              onSubmit={handleCreateProduct}
              className="rounded-xl border border-brand-200 bg-brand-50/40 p-4"
            >
              <div className="mb-3 flex items-center justify-between">
                <h3 className="text-xs font-semibold text-brand-800">新增门店在售商品</h3>
                <button
                  type="button"
                  onClick={() => setShowNewProduct(false)}
                  className="text-slate-400 hover:text-slate-600"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-6">
                <input
                  required
                  placeholder="SKU 编码（如 XM15U-512）"
                  value={newProduct.sku_code}
                  onChange={(e) => setNewProduct({ ...newProduct, sku_code: e.target.value })}
                  className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 font-mono text-xs"
                />
                <input
                  required
                  placeholder="型号名称（如 小米15 Ultra）"
                  value={newProduct.name}
                  onChange={(e) => setNewProduct({ ...newProduct, name: e.target.value })}
                  className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs"
                />
                <input
                  required
                  placeholder="品牌"
                  value={newProduct.brand}
                  onChange={(e) => setNewProduct({ ...newProduct, brand: e.target.value })}
                  className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs"
                />
                <input
                  required
                  placeholder="规格（如 16GB+512GB）"
                  value={newProduct.spec}
                  onChange={(e) => setNewProduct({ ...newProduct, spec: e.target.value })}
                  className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs"
                />
                <input
                  required
                  type="number"
                  min={1}
                  placeholder="门店标价 (元)"
                  value={newProduct.price}
                  onChange={(e) => setNewProduct({ ...newProduct, price: e.target.value })}
                  className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 font-mono text-xs"
                />
                <input
                  required
                  type="number"
                  min={0}
                  placeholder="库存数"
                  value={newProduct.stock}
                  onChange={(e) => setNewProduct({ ...newProduct, stock: e.target.value })}
                  className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 font-mono text-xs"
                />
              </div>
              <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
                <label className="inline-flex items-center gap-2 text-xs text-slate-700">
                  <input
                    type="checkbox"
                    checked={newProduct.subsidy_eligible}
                    onChange={(e) =>
                      setNewProduct({ ...newProduct, subsidy_eligible: e.target.checked })
                    }
                    className="rounded border-slate-300 text-brand-600"
                  />
                  支持 2026 数码国补（单价 ≤ 6000 元自动立减 15% 封顶 500 元）
                </label>
                <button
                  type="submit"
                  className="rounded-lg bg-brand-600 px-4 py-1.5 text-xs font-semibold text-white hover:bg-brand-700"
                >
                  确认新增
                </button>
              </div>
            </form>
          )}

          <div className="overflow-x-auto rounded-xl border border-slate-200/90 bg-white shadow-card">
            <table className="w-full min-w-[760px] border-collapse text-left text-xs">
              <thead>
                <tr className="border-b border-slate-200 bg-slate-50/90 text-[11px] font-semibold uppercase tracking-wide text-slate-500">
                  <th className="px-4 py-3">SKU</th>
                  <th className="px-4 py-3">商品型号与规格</th>
                  <th className="px-4 py-3">门店原价</th>
                  <th className="px-4 py-3">国补到手价</th>
                  <th className="px-4 py-3">实时库存</th>
                  <th className="px-4 py-3 text-right">操作</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {products.map((p) => {
                  const isEditing = editingProductId === p.id;
                  const subsidyPrice = calculateSubsidyPrice(p.price, p.subsidy_eligible);
                  const hasSubsidy = p.subsidy_eligible && subsidyPrice < p.price;
                  return (
                    <tr key={p.id} className="transition-colors hover:bg-slate-50/70">
                      <td className="px-4 py-3 font-mono text-[11px] text-slate-600">
                        {p.sku_code}
                      </td>
                      <td className="px-4 py-3">
                        <div className="font-semibold text-slate-900">{p.name}</div>
                        <div className="mt-0.5 text-[11px] text-slate-500">
                          {p.brand} · {p.spec}
                        </div>
                      </td>
                      <td className="px-4 py-3 font-mono tabular-nums text-slate-800">
                        {isEditing ? (
                          <input
                            type="number"
                            value={editProductDraft.price}
                            onChange={(e) =>
                              setEditProductDraft((d) => ({ ...d, price: e.target.value }))
                            }
                            className="w-24 rounded border border-brand-500 px-2 py-1 font-mono text-xs"
                          />
                        ) : (
                          `¥${p.price.toLocaleString()}`
                        )}
                      </td>
                      <td className="px-4 py-3">
                        {isEditing ? (
                          <label className="inline-flex items-center gap-1.5 text-[11px] text-slate-700">
                            <input
                              type="checkbox"
                              checked={editProductDraft.subsidy_eligible}
                              onChange={(e) =>
                                setEditProductDraft((d) => ({
                                  ...d,
                                  subsidy_eligible: e.target.checked,
                                }))
                              }
                            />
                            可享国补
                          </label>
                        ) : hasSubsidy ? (
                          <div className="flex items-center gap-1.5">
                            <span className="font-mono font-semibold tabular-nums text-emerald-700">
                              ¥{subsidyPrice.toLocaleString()}
                            </span>
                            <span className="rounded bg-emerald-50 px-1.5 py-0.5 text-[10px] font-medium text-emerald-700 ring-1 ring-emerald-200">
                              立减 ¥{p.price - subsidyPrice}
                            </span>
                          </div>
                        ) : (
                          <span className="text-slate-400">不参与国补</span>
                        )}
                      </td>
                      <td className="px-4 py-3">
                        {isEditing ? (
                          <input
                            type="number"
                            min={0}
                            value={editProductDraft.stock}
                            onChange={(e) =>
                              setEditProductDraft((d) => ({ ...d, stock: e.target.value }))
                            }
                            className="w-20 rounded border border-brand-500 px-2 py-1 font-mono text-xs"
                          />
                        ) : (
                          <span
                            className={`inline-flex items-center rounded-md border px-2 py-0.5 font-mono text-[11px] font-medium tabular-nums ${
                              p.stock === 0
                                ? "border-rose-200 bg-rose-50 text-rose-700"
                                : p.stock <= 3
                                  ? "border-amber-200 bg-amber-50 text-amber-800"
                                  : "border-emerald-200 bg-emerald-50 text-emerald-800"
                            }`}
                          >
                            {p.stock === 0 ? "缺货 (0)" : `${p.stock} 台`}
                          </span>
                        )}
                      </td>
                      <td className="px-4 py-3 text-right">
                        {isEditing ? (
                          <div className="inline-flex items-center gap-1.5">
                            <button
                              type="button"
                              onClick={() => handleSaveProduct(p.id)}
                              className="rounded-md bg-brand-600 px-2.5 py-1 text-[11px] font-medium text-white hover:bg-brand-700"
                            >
                              保存
                            </button>
                            <button
                              type="button"
                              onClick={() => setEditingProductId(null)}
                              className="rounded-md border border-slate-200 px-2 py-1 text-[11px] text-slate-600 hover:bg-slate-50"
                            >
                              取消
                            </button>
                          </div>
                        ) : (
                          <button
                            type="button"
                            onClick={() => handleStartEditProduct(p)}
                            className="inline-flex items-center gap-1 rounded-md border border-slate-200 bg-white px-2.5 py-1 text-[11px] font-medium text-slate-700 hover:bg-slate-50"
                          >
                            <Edit3 className="h-3 w-3" />
                            改价/库存
                          </button>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {/* Tab 4: Policies Knowledge Base */}
      {activeTab === "policies" && (
        <section className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <p className="text-xs text-slate-500">
              当前共 {policies.length} 条政策文档（其中{" "}
              <span className="font-semibold text-rose-700">{expiredPoliciesCount} 条已过期</span>
              ，命中后由代码层硬拦截）
            </p>
            <button
              type="button"
              onClick={() => setShowNewPolicy((v) => !v)}
              className="inline-flex items-center gap-1.5 rounded-lg bg-brand-600 px-3.5 py-1.5 text-xs font-semibold text-white shadow-card hover:bg-brand-700"
            >
              <Plus className="h-3.5 w-3.5" />
              新增政策文档
            </button>
          </div>

          {showNewPolicy && (
            <form
              onSubmit={handleCreatePolicy}
              className="rounded-xl border border-brand-200 bg-brand-50/40 p-4"
            >
              <div className="mb-3 flex items-center justify-between">
                <h3 className="text-xs font-semibold text-brand-800">
                  新增门店政策（自动重建 Chroma 检索索引）
                </h3>
                <button
                  type="button"
                  onClick={() => setShowNewPolicy(false)}
                  className="text-slate-400 hover:text-slate-600"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                <input
                  placeholder="编号（留空自动生成，如 POL-08）"
                  value={newPolicy.policy_code}
                  onChange={(e) => setNewPolicy({ ...newPolicy, policy_code: e.target.value })}
                  className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 font-mono text-xs"
                />
                <input
                  required
                  placeholder="政策标题"
                  value={newPolicy.title}
                  onChange={(e) => setNewPolicy({ ...newPolicy, title: e.target.value })}
                  className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs sm:col-span-2"
                />
              </div>
              <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2">
                <div>
                  <label className="mb-1 block text-[11px] font-medium text-slate-600">
                    生效日期 (effective_from)
                  </label>
                  <input
                    required
                    type="date"
                    value={newPolicy.effective_from}
                    onChange={(e) =>
                      setNewPolicy({ ...newPolicy, effective_from: e.target.value })
                    }
                    className="w-full rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-[11px] font-medium text-slate-600">
                    截止日期 (expires_at，过期后自动代码硬拦截，留空长期有效)
                  </label>
                  <input
                    type="date"
                    value={newPolicy.expires_at}
                    onChange={(e) => setNewPolicy({ ...newPolicy, expires_at: e.target.value })}
                    className="w-full rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs"
                  />
                </div>
              </div>
              <div className="mt-3">
                <textarea
                  required
                  rows={3}
                  placeholder="政策正文条款（供 RAG 检索与原文引用）"
                  value={newPolicy.content}
                  onChange={(e) => setNewPolicy({ ...newPolicy, content: e.target.value })}
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs"
                />
              </div>
              <div className="mt-3 flex justify-end">
                <button
                  type="submit"
                  className="rounded-lg bg-brand-600 px-4 py-1.5 text-xs font-semibold text-white hover:bg-brand-700"
                >
                  保存并重建索引
                </button>
              </div>
            </form>
          )}

          <div className="grid grid-cols-1 gap-3.5 md:grid-cols-2">
            {policies.map((pol) => (
              <article
                key={pol.id}
                className={`rounded-xl border bg-white p-4 shadow-card ${
                  pol.is_expired ? "border-rose-200/90" : "border-slate-200/90"
                }`}
              >
                <div className="flex items-start justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="rounded bg-slate-100 px-2 py-0.5 font-mono text-xs font-semibold text-brand-700">
                      {pol.policy_code}
                    </span>
                    <h3 className="text-sm font-semibold text-slate-900">{pol.title}</h3>
                  </div>
                  <PolicyStatusBadge isExpired={pol.is_expired} isActive={pol.is_active} />
                </div>

                <p className="mt-2.5 text-xs leading-6 text-slate-600">{pol.content}</p>

                <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-2.5 font-mono text-[11px] text-slate-500">
                  <span>生效：{pol.effective_from}</span>
                  <span className={pol.is_expired ? "font-semibold text-rose-600" : ""}>
                    截止：{pol.expires_at ?? "长期有效"}
                  </span>
                </div>
              </article>
            ))}
          </div>
        </section>
      )}
    </div>
  );
}

export default function AdminPage() {
  return (
    <Suspense
      fallback={
        <div className="rounded-xl border border-slate-200 bg-white p-8 text-center text-xs text-slate-500">
          正在加载运营审批工作台...
        </div>
      }
    >
      <AdminConsoleInner />
    </Suspense>
  );
}
