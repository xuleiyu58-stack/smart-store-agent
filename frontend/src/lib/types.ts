export type ChatIntent =
  | "policy_qa"
  | "policy_expired"
  | "product_lookup"
  | "approval_required"
  | "unanswered"
  | "write_refused";

export type ApprovalStatus = "pending" | "approved" | "rejected";
export type UnansweredStatus = "open" | "resolved";

export type EvalCategory =
  | "policy_qa"
  | "policy_expired"
  | "product_lookup"
  | "unanswered"
  | "write_refused";

export interface ApiErrorBody {
  detail: string;
  code?: string;
}

export interface HealthResponse {
  status: string;
  db_backend: string;
  redis_connected: boolean;
  llm_configured: boolean;
}

export interface ExecutionStep {
  node: string;
  label: string;
  ms: number;
}

export interface PolicyCitation {
  policy_code: string;
  title: string;
  snippet: string;
}

export interface ExpiredPolicyNotice {
  policy_code: string;
  title: string;
  expires_at: string;
}

export interface ChatRequest {
  question: string;
  thread_id?: string | null;
  client_id?: string;
}

export interface ChatResponse {
  run_id: string;
  trace_id: string;
  thread_id: string;
  intent: ChatIntent;
  answer: string;
  citations: PolicyCitation[];
  expired_policies: ExpiredPolicyNotice[];
  approval_id: string | null;
  approval_status: ApprovalStatus | null;
  unanswered_logged: boolean;
  used_llm: boolean;
  cache_hit: boolean;
  latency_ms: number;
  steps: ExecutionStep[];
}

export interface ApprovalItem {
  approval_id: string;
  thread_id: string;
  order_no: string;
  action_type: string;
  reason: string;
  status: ApprovalStatus;
  reviewer_note: string | null;
  created_at: string;
  decided_at?: string | null;
}

export interface ApprovalListResponse {
  items: ApprovalItem[];
}

export interface ApprovalDecisionRequest {
  approved: boolean;
  reviewer_note?: string | null;
}

export interface ApprovalDecisionResponse {
  approval_id: string;
  status: ApprovalStatus;
  resumed_answer: string;
  decided_at: string;
}

export interface UnansweredQuestionItem {
  id: number;
  question: string;
  thread_id: string;
  top_score: number | null;
  status: UnansweredStatus;
  resolved_answer: string | null;
  resolved_policy_code?: string | null;
  created_at: string;
  resolved_at?: string | null;
}

export interface UnansweredListResponse {
  items: UnansweredQuestionItem[];
}

export interface ResolveUnansweredRequest {
  title: string;
  answer: string;
  expires_at?: string | null;
}

export interface ResolveUnansweredResponse {
  id: number;
  status: UnansweredStatus;
  policy_code: string;
}

export interface ProductItem {
  id: number;
  sku_code: string;
  name: string;
  brand: string;
  spec: string;
  price: number;
  subsidy_eligible: boolean;
  stock: number;
  updated_at?: string;
}

export interface ProductListResponse {
  items: ProductItem[];
}

export interface ProductCreateRequest {
  sku_code: string;
  name: string;
  brand: string;
  spec: string;
  price: number;
  subsidy_eligible: boolean;
  stock: number;
}

export interface ProductUpdateRequest {
  name?: string;
  brand?: string;
  spec?: string;
  price?: number;
  subsidy_eligible?: boolean;
  stock?: number;
}

export interface PolicyItem {
  id: number;
  policy_code: string;
  title: string;
  content: string;
  effective_from: string;
  expires_at: string | null;
  is_expired: boolean;
  is_active: boolean;
  created_at?: string;
}

export interface PolicyListResponse {
  items: PolicyItem[];
}

export interface PolicyCreateRequest {
  policy_code?: string;
  title: string;
  content: string;
  effective_from: string;
  expires_at?: string | null;
  is_active?: boolean;
}

export interface EvalMetrics {
  total_cases: number;
  passed_cases: number;
  overall_accuracy: number;
  expired_block_rate: number;
  unanswered_refusal_rate: number;
  avg_ttft_ms: number;
  avg_latency_ms: number;
  baseline_accuracy?: number;
  evaluated_at: string;
}

export interface EvalCaseResult {
  id: string;
  category: EvalCategory;
  question: string;
  expected_intent: ChatIntent;
  actual_intent: ChatIntent;
  expected_behavior: string;
  actual_answer: string;
  passed: boolean;
  latency_ms: number;
  ttft_ms?: number;
  citations?: string[];
  notes?: string;
}

export interface EvalSummaryResponse {
  metrics: EvalMetrics;
  cases: EvalCaseResult[];
}

export interface AgentRunItem {
  id?: number;
  run_id: string;
  trace_id: string;
  thread_id: string;
  question: string;
  intent: ChatIntent;
  used_llm: boolean;
  cache_hit: boolean;
  latency_ms: number;
  steps?: ExecutionStep[];
  status: string;
  created_at: string;
}

export interface AgentRunListResponse {
  items: AgentRunItem[];
}

export interface StreamChatHandlers {
  onNode?: (step: ExecutionStep) => void;
  onToken?: (delta: string) => void;
  onDone?: (response: ChatResponse) => void;
  onError?: (error: Error) => void;
}
