import { mockBackend } from "./mock";
import type {
  AgentRunListResponse,
  ApiErrorBody,
  ApprovalDecisionRequest,
  ApprovalDecisionResponse,
  ApprovalListResponse,
  ApprovalStatus,
  ChatRequest,
  ChatResponse,
  EvalSummaryResponse,
  ExecutionStep,
  HealthResponse,
  PolicyCreateRequest,
  PolicyItem,
  PolicyListResponse,
  ProductCreateRequest,
  ProductItem,
  ProductListResponse,
  ProductUpdateRequest,
  ResolveUnansweredRequest,
  ResolveUnansweredResponse,
  StreamChatHandlers,
  UnansweredListResponse,
  UnansweredStatus,
} from "./types";

const API_BASE_URL = (
  process.env.NEXT_PUBLIC_API_BASE_URL || "http://127.0.0.1:8000"
).replace(/\/+$/, "");

const ENV_USE_MOCK = process.env.NEXT_PUBLIC_USE_MOCK === "true";
const MOCK_OVERRIDE_KEY = `smart_store_mock_override_${ENV_USE_MOCK ? "1" : "0"}`;

type MockListener = (useMock: boolean) => void;
const listeners = new Set<MockListener>();

export function getApiBaseUrl(): string {
  return API_BASE_URL;
}

export function isMockMode(): boolean {
  if (typeof window === "undefined") {
    return ENV_USE_MOCK;
  }
  const saved = window.sessionStorage.getItem(MOCK_OVERRIDE_KEY);
  if (saved === "true") return true;
  if (saved === "false") return false;
  return ENV_USE_MOCK;
}

export function setMockMode(enabled: boolean): void {
  if (typeof window !== "undefined") {
    window.sessionStorage.setItem(MOCK_OVERRIDE_KEY, enabled ? "true" : "false");
  }
  listeners.forEach((fn) => fn(enabled));
}

export function subscribeMockMode(listener: MockListener): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

export class ApiError extends Error {
  status: number;
  code?: string;

  constructor(status: number, detail: string, code?: string) {
    super(detail);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
  }
}

async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  const url = `${API_BASE_URL}${path}`;
  let response: Response;
  try {
    response = await fetch(url, {
      ...init,
      headers: {
        "Content-Type": "application/json",
        ...(init?.headers ?? {}),
      },
    });
  } catch {
    throw new ApiError(
      0,
      `无法连接后端服务 ${API_BASE_URL}（如尚未启动后端，可在右上角切换至 Mock 预览模式）`,
      "NETWORK_ERROR"
    );
  }

  if (!response.ok) {
    let detail = `请求失败 (${response.status})`;
    let code: string | undefined;
    try {
      const body = (await response.json()) as Partial<ApiErrorBody>;
      if (body.detail) detail = body.detail;
      if (body.code) code = body.code;
    } catch {
      // ignore non-json error body
    }
    throw new ApiError(response.status, detail, code);
  }

  return (await response.json()) as T;
}

export async function getHealth(): Promise<HealthResponse> {
  if (isMockMode()) return mockBackend.getHealth();
  return requestJson<HealthResponse>("/api/v1/health");
}

export async function sendChat(req: ChatRequest): Promise<ChatResponse> {
  if (isMockMode()) return mockBackend.sendChat(req);
  return requestJson<ChatResponse>("/api/v1/chat", {
    method: "POST",
    body: JSON.stringify(req),
  });
}

export async function streamChat(
  req: ChatRequest,
  handlers: StreamChatHandlers,
  signal?: AbortSignal
): Promise<void> {
  if (isMockMode()) {
    return mockBackend.streamChat(req, handlers, signal);
  }

  const url = `${API_BASE_URL}/api/v1/chat/stream`;
  let response: Response;
  try {
    response = await fetch(url, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Accept: "text/event-stream",
      },
      body: JSON.stringify(req),
      signal,
    });
  } catch (err) {
    if ((err as Error)?.name === "AbortError") return;
    handlers.onError?.(
      new ApiError(
        0,
        `无法连接流式接口 ${url}（请确认 FastAPI 后端已启动，或切换至 Mock 模式预览）`,
        "NETWORK_ERROR"
      )
    );
    return;
  }

  if (!response.ok || !response.body) {
    let detail = `流式请求失败 (${response.status})`;
    let code: string | undefined;
    try {
      const body = (await response.json()) as Partial<ApiErrorBody>;
      if (body.detail) detail = body.detail;
      if (body.code) code = body.code;
    } catch {
      // ignore
    }
    handlers.onError?.(new ApiError(response.status, detail, code));
    return;
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder("utf-8");
  let buffer = "";

  const dispatchEventBlock = (rawBlock: string) => {
    const lines = rawBlock.replace(/\r\n/g, "\n").split("\n");
    let eventName = "message";
    const dataLines: string[] = [];

    for (const line of lines) {
      if (line.startsWith("event:")) {
        eventName = line.slice(6).trim();
      } else if (line.startsWith("data:")) {
        dataLines.push(line.slice(5).trimStart());
      }
    }

    if (dataLines.length === 0) return;
    const rawData = dataLines.join("\n");

    try {
      const parsed = JSON.parse(rawData);
      if (eventName === "node") {
        handlers.onNode?.(parsed as ExecutionStep);
      } else if (eventName === "token") {
        if (typeof parsed.delta === "string") {
          handlers.onToken?.(parsed.delta);
        }
      } else if (eventName === "done") {
        handlers.onDone?.(parsed as ChatResponse);
      } else if (eventName === "error") {
        handlers.onError?.(new ApiError(500, parsed.detail || "流式响应发生错误", parsed.code));
      }
    } catch {
      // ignore malformed keepalive lines
    }
  };

  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const normalized = buffer.replace(/\r\n/g, "\n");
      const blocks = normalized.split("\n\n");
      buffer = blocks.pop() ?? "";
      for (const block of blocks) {
        if (block.trim()) {
          dispatchEventBlock(block);
        }
      }
    }
    if (buffer.trim()) {
      dispatchEventBlock(buffer);
    }
  } catch (err) {
    if ((err as Error)?.name === "AbortError") return;
    handlers.onError?.(err instanceof Error ? err : new Error("SSE 流读取中断"));
  } finally {
    reader.releaseLock();
  }
}

export async function getApprovals(status?: ApprovalStatus): Promise<ApprovalListResponse> {
  if (isMockMode()) return mockBackend.getApprovals(status);
  const query = status ? `?status=${encodeURIComponent(status)}` : "";
  return requestJson<ApprovalListResponse>(`/api/v1/approvals${query}`);
}

export async function decideApproval(
  approvalId: string,
  payload: ApprovalDecisionRequest
): Promise<ApprovalDecisionResponse> {
  if (isMockMode()) return mockBackend.decideApproval(approvalId, payload);
  return requestJson<ApprovalDecisionResponse>(
    `/api/v1/approvals/${encodeURIComponent(approvalId)}/decision`,
    {
      method: "POST",
      body: JSON.stringify(payload),
    }
  );
}

export async function getUnanswered(status?: UnansweredStatus): Promise<UnansweredListResponse> {
  if (isMockMode()) return mockBackend.getUnanswered(status);
  const query = status ? `?status=${encodeURIComponent(status)}` : "";
  return requestJson<UnansweredListResponse>(`/api/v1/unanswered${query}`);
}

export async function resolveUnanswered(
  id: number,
  payload: ResolveUnansweredRequest
): Promise<ResolveUnansweredResponse> {
  if (isMockMode()) return mockBackend.resolveUnanswered(id, payload);
  return requestJson<ResolveUnansweredResponse>(`/api/v1/unanswered/${id}/resolve`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function getProducts(): Promise<ProductListResponse> {
  if (isMockMode()) return mockBackend.getProducts();
  return requestJson<ProductListResponse>("/api/v1/products");
}

export async function createProduct(payload: ProductCreateRequest): Promise<ProductItem> {
  if (isMockMode()) return mockBackend.createProduct(payload);
  return requestJson<ProductItem>("/api/v1/products", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function updateProduct(
  id: number,
  payload: ProductUpdateRequest
): Promise<ProductItem> {
  if (isMockMode()) return mockBackend.updateProduct(id, payload);
  return requestJson<ProductItem>(`/api/v1/products/${id}`, {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

export async function getPolicies(): Promise<PolicyListResponse> {
  if (isMockMode()) return mockBackend.getPolicies();
  return requestJson<PolicyListResponse>("/api/v1/policies");
}

export async function createPolicy(payload: PolicyCreateRequest): Promise<PolicyItem> {
  if (isMockMode()) return mockBackend.createPolicy(payload);
  return requestJson<PolicyItem>("/api/v1/policies", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function getEvalSummary(): Promise<EvalSummaryResponse> {
  if (isMockMode()) return mockBackend.getEvalSummary();
  return requestJson<EvalSummaryResponse>("/api/v1/eval/summary");
}

export async function getAgentRuns(limit = 20): Promise<AgentRunListResponse> {
  if (isMockMode()) return mockBackend.getAgentRuns(limit);
  return requestJson<AgentRunListResponse>(`/api/v1/runs?limit=${limit}`);
}
