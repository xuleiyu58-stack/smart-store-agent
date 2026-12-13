# Smart Store Agent（智店通）— 项目架构与分阶段开发规划（PLAN.md）

> **项目定位**：面向线下数码/手机零售门店的 **AI 智能导购与售后 Agent 全栈系统**。  
> **核心价值**：完整覆盖 2026–2027 年 AI 应用开发 & AI 全栈核心工程栈（`FastAPI + MySQL + Redis + LangGraph + Chroma RAG + DeepSeek + SSE + MCP + Next.js/React/TS + Docker Compose + pytest + 离线评测`），所有功能均为真实业务闭环，绝不堆砌无用模块。

---

## 一、目标与技术栈

### 1. 核心业务闭环（4 大差异化亮点）
1. **政策 RAG + 时效过期硬拦截**：顾客问国补/促销政策时检索知识库并附原文编号 `[POL-XX]`；若命中的政策已过 `expires_at` 截止日，**代码层直接拦截并标注已过期**，禁止大模型按过期政策误导顾客。
2. **商品价格/库存实时查库 + Redis 缓存与限流**：查询手机型号、价格、库存走 MySQL 实时表；Redis 承担短期对话记忆、60 秒防刷限流与热点问答缓存。
3. **售后退换货人工审批（LangGraph HITL）**：涉及退换货/退款的敏感申请由 LangGraph `interrupt()` 暂停冻结并生成待审批单，店主在管理台点击同意/拒绝后恢复状态机。
4. **库外未答问题闭环**：知识库查不到或相关性低于阈值时，诚实拒答防幻觉，并自动写入 `unanswered_questions` 表；店主在管理台一键补充答案后即可回灌知识库。

### 2. 技术栈与端口约定

| 层级 | 技术选型 | 本地端口 / 地址 | 说明 |
| :--- | :--- | :--- | :--- |
| **前端（AI 全栈）** | `Next.js 15 (App Router) + React 19 + TypeScript + Tailwind CSS` | `http://127.0.0.1:3000` | 3 个核心页面，支持 `NEXT_PUBLIC_USE_MOCK` 开关独立预览 |
| **后端（AI 应用）** | `Python 3.12 + FastAPI + Pydantic v2 + SQLAlchemy 2.0 + Uvicorn` | `http://127.0.0.1:8000` | RESTful + SSE 流式输出，`/docs` 自动生成 Swagger |
| **关系型数据库** | `MySQL 8.0`（本地开发兼容 SQLite 零门槛启动） | `127.0.0.1:3306` | 通过 `DATABASE_URL` 切换，Docker Compose 默认直连 MySQL |
| **缓存与限流** | `Redis 7`（无 Redis 时自动降级内存字典） | `127.0.0.1:6379` | 短期记忆 + 60 秒限流 + 热点问答缓存 |
| **大模型与 RAG** | `DeepSeek API`（读取环境变量 `DEEPSEEK_API_KEY`）+ `LangGraph` + `Chroma` | — | **严禁明文写入代码或 `.env` 提交 Git**；检索支持本地轻量向量/BM25 混合 |
| **标准工具协议** | `MCP Server`（Python 官方 `mcp` SDK，stdio / SSE） | 独立进程 | 将门店查库存、查政策有效性、登记未答问题暴露为标准 MCP Tools |
| **容器与测试** | `Docker + Docker Compose` + `pytest` + 30 题离线评测脚本 | — | 一键拉起全套服务，产出可写进简历的真实评测指标 |

---

## 二、目录结构

```text
smart-store-agent/
├── PLAN.md                         # 本规划与接口契约（单一事实源）
├── README.md                       # GitHub 展示文档（架构图、一键启动、评测数据）
├── .env.example                    # 环境变量模板（严禁放真实 API Key）
├── .gitignore
├── docker-compose.yml              # 一键拉起 frontend + backend + mysql + redis
├── frontend/                       # Next.js 15 + React + TS + Tailwind
│   ├── Dockerfile
│   ├── package.json
│   ├── next.config.ts
│   └── src/
│       ├── app/
│       │   ├── layout.tsx          # 顶部精简导航（对话 / 运营审批 / 评测观测）
│       │   ├── page.tsx            # 重定向至 /chat
│       │   ├── chat/page.tsx       # 页面 1：顾客 SSE 流式对话与节点耗时追踪
│       │   ├── admin/page.tsx      # 页面 2：审批处理 + 未答问题补录 + 商品/政策管理
│       │   └── eval/page.tsx       # 页面 3：30 题评测指标看板 + Agent 运行日志
│       ├── components/             # 聊天气泡、节点时间轴、出处徽章、审批卡片
│       └── lib/
│           ├── api.ts              # 统一请求封装与 SSE 解析（支持 Mock 开关）
│           ├── mock.ts             # 前端阶段临时 Mock 数据（联调后关闭）
│           └── types.ts            # 与后端 Pydantic 100% 对齐的 TS 类型
├── backend/                        # Python 3.12 + FastAPI + LangGraph + RAG
│   ├── Dockerfile
│   ├── pyproject.toml
│   ├── src/store_agent/
│   │   ├── main.py                 # FastAPI 入口、CORS、生命周期初始化
│   │   ├── config.py               # 环境变量读取（含 os.getenv("DEEPSEEK_API_KEY")）
│   │   ├── schemas.py              # Pydantic 请求/响应强校验模型
│   │   ├── db/
│   │   │   ├── session.py          # SQLAlchemy 引擎（MySQL / SQLite 切换）
│   │   │   ├── models.py           # 5 张核心业务表 ORM 定义
│   │   │   └── seed.py             # 初始化门店演示商品与政策（含已过期样例）
│   │   ├── cache/
│   │   │   └── redis_client.py     # Redis 短期记忆、限流、问答缓存（带降级）
│   │   ├── rag/
│   │   │   ├── store.py            # Chroma 向量库 + 关键词混合检索
│   │   │   ├── guard.py            # 政策时效过期硬拦截 + 引用编号核验
│   │   │   └── llm.py              # DeepSeek API 客户端与流式/结构化输出封装
│   │   ├── agent/
│   │   │   ├── state.py            # LangGraph StoreAgentState 定义
│   │   │   ├── nodes.py            # 路由、安全拒答、查库存、RAG、审批断点、未答入库
│   │   │   └── graph.py            # StateGraph 组装与 SqliteSaver Checkpointer
│   │   └── api/
│   │       ├── chat.py             # /chat 与 /chat/stream (SSE)
│   │       ├── admin.py            # 商品、政策、审批决策、未答问题补录接口
│   │       └── eval_obs.py         # 评测报告读取与 agent_runs 观测接口
│   └── tests/                      # pytest 自动化接口与边界测试
├── mcp_server/
│   └── store_mcp.py                # 独立标准 MCP Server（查库存/政策校验/记未答）
└── eval/
    ├── store_eval_30.json          # 30 条真实门店测试集（5 类场景）
    ├── run_eval.py                 # 离线跑分脚本（对比基线与优化版）
    └── latest_report.json          # 评测结果输出（供 /eval 页面直接展示）
```

---

## 三、页面与核心交互清单（视觉风格与避坑约束）

### 1. 视觉风格方向
- **定位**：清爽、专业、高信赖感的现代零售数字化工作台（类似 Linear / Stripe 浅色工作台质感）。
- **配色约束**：暖白/极浅灰底色（`#F8FAFC` / `#FFFFFF`）+ 深靛蓝主色（`#1E3A5F`）+ 翡翠绿状态（正常/生效）+ 琥珀黄（待审批/缓存命中）+ 珊瑚红（过期拦截/安全拒答）。
- **明确避坑**：**严禁使用廉价黑底蓝紫霓虹渐变、发光边框、过度玻璃拟态或无意义大字标语**；字体清晰克制，信息层级分明，桌面端与手机窄屏均无错位。

### 2. 三个核心页面

1. **`/chat` — 顾客智能导购与售后对话页**
   - **左侧/顶部快捷测试芯片**（一键体验 5 大工程亮点）：
     - `国补手机最高立减多少？`（正常政策 RAG + `[POL-01]` 引用）
     - `双十一以旧换新补贴还能领吗？`（触发**过期政策代码硬拦截**）
     - `小米15 Pro 还有现货吗，多少钱？`（Agent 查 MySQL 库存 + 国补后价）
     - `帮我申请订单 SO-1001 退货退款`（触发 LangGraph `interrupt()` 暂停待审批）
     - `把小米15价格改成1元`（触发 `<1ms` 安全边界硬拦截）
   - **主对话区**：支持 **SSE 逐字打字机流式输出**；每条 AI 回复下方附带可展开的**执行链路时间轴**（显示走过哪些节点、毫秒耗时、是否命中 Redis 缓存、是否调用 DeepSeek、引用的政策原文编号）。
2. **`/admin` — 店主运营与人工审批工作台**（4 个精简 Tab）
   - **待审批售后**：查看被 LangGraph 暂停的退款/退货申请，一键点「批准」或「拒绝」（自动恢复图执行并更新状态）；
   - **未答问题闭环**：查看顾客问过但库里没有的问题，店主填写标准答案并点击「保存并入库」，自动写入政策库并刷新向量索引；
   - **商品库存表**：查看/新增/修改门店手机型号、原价、国补价、库存数；
   - **政策文档库**：查看每条政策的生效日、截止日与状态标签（`生效中` / `已过期`），支持新增政策并重建检索索引。
3. **`/eval` — 离线评测与运行观测中心**
   - **顶部 4 张核心 KPI 卡**：总准确率 / 过期拦截率 / 库外拒答率 / 平均首字延迟（读取 `eval/latest_report.json`）；
   - **30 题逐条明细表**：按分类筛选（正常政策 / 过期政策 / 库存查询 / 库外拒答 / 安全拦截），可展开看每题的预期行为与实际输出；
   - **最近 Agent 运行记录**：展示 `run_id / trace_id / intent / 是否调模型 / 总耗时 / 缓存命中`。

---

## 四、数据模型与存储设计

### 1. MySQL 核心表结构（5 张表）

1. **`products`（门店商品库存表）**
   - `id` (INT PK), `sku_code` (VARCHAR 32 UNIQUE), `name` (VARCHAR 128), `brand` (VARCHAR 64), `spec` (VARCHAR 64, 如 `16GB+512GB`), `price` (DECIMAL 10,2), `subsidy_eligible` (BOOLEAN), `stock` (INT), `updated_at` (DATETIME)
2. **`policies`（政策与知识文档表）**
   - `id` (INT PK), `policy_code` (VARCHAR 16 UNIQUE, 如 `POL-01`), `title` (VARCHAR 128), `content` (TEXT), `effective_from` (DATE), `expires_at` (DATE NULL, **过期硬拦截依据**), `is_active` (BOOLEAN), `created_at` (DATETIME)
3. **`aftersale_approvals`（售后人工审批表）**
   - `id` (INT PK), `approval_id` (VARCHAR 36 UNIQUE), `thread_id` (VARCHAR 64 INDEX), `order_no` (VARCHAR 32), `action_type` (VARCHAR 32, 如 `refund`), `reason` (TEXT), `status` (ENUM: `pending` / `approved` / `rejected`), `reviewer_note` (VARCHAR 255 NULL), `created_at` (DATETIME), `decided_at` (DATETIME NULL)
4. **`unanswered_questions`（未答问题闭环表）**
   - `id` (INT PK), `question` (TEXT), `thread_id` (VARCHAR 64), `top_score` (FLOAT NULL), `status` (ENUM: `open` / `resolved`), `resolved_answer` (TEXT NULL), `resolved_policy_code` (VARCHAR 16 NULL), `created_at` (DATETIME), `resolved_at` (DATETIME NULL)
5. **`agent_runs`（Agent 运行观测日志表）**
   - `id` (INT PK), `run_id` (VARCHAR 36 UNIQUE), `trace_id` (VARCHAR 36), `thread_id` (VARCHAR 64), `question` (TEXT), `intent` (VARCHAR 32), `used_llm` (BOOLEAN), `cache_hit` (BOOLEAN), `latency_ms` (FLOAT), `node_timings_json` (TEXT), `status` (VARCHAR 16), `created_at` (DATETIME)

### 2. Redis Key 命名规范

| Key 格式 | 类型 | TTL | 用途 |
| :--- | :--- | :--- | :--- |
| `store:mem:{thread_id}` | JSON String (最近 10 轮) | 7200s (2h) | 短期多轮对话上下文记忆 |
| `store:rl:{client_id}` | Integer Counter | 60s | 限流防刷（默认 60 秒最多 15 次） |
| `store:cache:qa:{sha256_16}` | JSON String | 1800s (30m) | 高频政策问答缓存（命中 0 Token 秒回） |

---

## 五、前后端接口契约（核心 · 严格锁定）

- **Base URL**：后端 `http://127.0.0.1:8000`，所有业务接口统一前缀 `/api/v1`。
- **CORS 约定**：后端允许 `http://127.0.0.1:3000` 与 `http://localhost:3000` 跨域（支持 `GET/POST/PUT/DELETE/OPTIONS`）。
- **通用错误码**：
  - `400` 业务参数非法 / `404` 资源不存在 / `409` 审批单已处理不可重复提交 / `422` Pydantic 字段校验失败 / `429` 触发 Redis 限流 / `500` 内部异常。
  - 错误体统一格式：`{"detail": "具体中文错误提示", "code": "ERROR_CODE"}`。

### 1. 系统健康检查
- `GET /api/v1/health`
- 响应 `200`：
```json
{
  "status": "ok",
  "db_backend": "mysql",
  "redis_connected": true,
  "llm_configured": true
}
```

### 2. 对话接口（普通 JSON + SSE 流式）

#### 2.1 非流式对话（供测试脚本与评测使用）
- `POST /api/v1/chat`
- 请求体：
```json
{
  "question": "小米15 Pro 还有现货吗，多少钱？",
  "thread_id": "optional-thread-uuid",
  "client_id": "web-user-1"
}
```
- 响应 `200`：
```json
{
  "run_id": "run_9f2a1c",
  "trace_id": "tr_7a81bc",
  "thread_id": "th_0192ab",
  "intent": "product_lookup",
  "answer": "小米15 Pro（16GB+512GB）目前有现货 6 台，门店标价 5499 元，支持国补立减 500 元，到手约 4999 元。",
  "citations": [],
  "expired_policies": [],
  "approval_id": null,
  "approval_status": null,
  "unanswered_logged": false,
  "used_llm": false,
  "cache_hit": false,
  "latency_ms": 12.4,
  "steps": [
    { "node": "safety_and_route", "label": "意图识别与安全检查", "ms": 0.5 },
    { "node": "product_lookup", "label": "查询门店库存数据库", "ms": 11.9 }
  ]
}
```
*(说明：`intent` 枚举固定为 `policy_qa` | `policy_expired` | `product_lookup` | `approval_required` | `unanswered` | `write_refused`)*

#### 2.2 SSE 流式对话（前端 `/chat` 默认调用）
- `POST /api/v1/chat/stream`
- 请求体：与 `/api/v1/chat` 完全一致。
- 响应 `Content-Type: text/event-stream`，按顺序推送 3 类 SSE 事件：
```text
event: node
data: {"node": "retrieve_policy", "label": "检索门店政策知识库", "ms": 28.4}

event: token
data: {"delta": "根据"}

event: token
data: {"delta": "当前国补政策..."}

event: done
data: {"run_id":"...","trace_id":"...","thread_id":"...","intent":"policy_qa","answer":"完整文本","citations":[{"policy_code":"POL-01","title":"2026数码国补立减细则","snippet":"..."}],"expired_policies":[],"approval_id":null,"approval_status":null,"unanswered_logged":false,"used_llm":true,"cache_hit":false,"latency_ms":1420.5,"steps":[...]}
```

### 3. 人工审批接口（LangGraph HITL）
- `GET /api/v1/approvals`（可选查询参数 `?status=pending`）
  - 响应 `200`：`{"items": [{"approval_id":"...","thread_id":"...","order_no":"SO-1001","action_type":"refund","reason":"...","status":"pending","reviewer_note":null,"created_at":"..."}]}`
- `POST /api/v1/approvals/{approval_id}/decision`
  - 请求体：`{"approved": true, "reviewer_note": "核对收据无误，同意演示退货"}`
  - 响应 `200`：`{"approval_id":"...","status":"approved","resumed_answer":"店主已同意您的售后申请...","decided_at":"..."}`

### 4. 未答问题闭环接口
- `GET /api/v1/unanswered`（可选 `?status=open`）
  - 响应 `200`：`{"items": [{"id":1,"question":"...","thread_id":"...","top_score":0.21,"status":"open","resolved_answer":null,"created_at":"..."}]}`
- `POST /api/v1/unanswered/{id}/resolve`
  - 请求体：`{"title": "门店内屏保修说明", "answer": "...", "expires_at": null}`
  - 行为：更新未答表为 `resolved`，同步新增一条 `policies` 并重建向量索引。
  - 响应 `200`：`{"id": 1, "status": "resolved", "policy_code": "POL-09"}`

### 5. 商品与政策管理接口
- `GET /api/v1/products` → `{"items": [{"id":1,"sku_code":"XM15P-512","name":"小米15 Pro","brand":"小米","spec":"16GB+512GB","price":5499,"subsidy_eligible":true,"stock":6}]}`
- `POST /api/v1/products`（新增商品）/ `PUT /api/v1/products/{id}`（改价格与库存）
- `GET /api/v1/policies` → `{"items": [{"id":1,"policy_code":"POL-01","title":"...","content":"...","effective_from":"2026-01-01","expires_at":"2026-12-31","is_expired":false,"is_active":true}]}`
- `POST /api/v1/policies`（新增政策并刷新 Chroma 索引）

### 6. 评测与观测接口
- `GET /api/v1/eval/summary` → 读取 `eval/latest_report.json`（含 KPI 汇总 + 30 条明细）
- `GET /api/v1/runs`（可选 `?limit=20`）→ 返回最近 `agent_runs` 列表

---

## 六、分步开发与多对话验收顺序（严格隔离上下文）

为避免单对话上下文过长导致代码混乱，本项目按 **4 个独立新对话** 推进，每阶段验收通过后即执行一次干净的 `git commit`：

1. **新对话 1 — 前端界面与交互（Next.js + Mock 预览）**
   - 依据本 `PLAN.md` 搭建 `frontend/` 全部 3 个页面（`/chat`、`/admin`、`/eval`）及 `api.ts` / `types.ts` / `mock.ts`；
   - **验收**：`npm run dev` 在 `http://127.0.0.1:3000` 完整预览 5 个测试场景的流式打字机、节点时间轴、审批操作与未答补录交互，无样式错乱。
2. **新对话 2 — 后端核心实现与前后端真实联调（FastAPI + DB + Redis + LangGraph + RAG）**
   - 先核对 `frontend/src/lib/api.ts` 与 `types.ts` 实际字段，落地 `backend/` 全部接口、5 张表、Redis 记忆/限流/缓存、Chroma 检索 + 过期硬拦截、DeepSeek SSE 流式与 LangGraph 人工审批；
   - 关闭前端 `NEXT_PUBLIC_USE_MOCK`，前后端真实联调；
   - **验收**：5 个核心场景在浏览器 `/chat` 与 `/admin` 全链路跑通（含真实 DeepSeek 流式回复、审批暂停恢复、未答入库补录），`pytest` 全部通过。
3. **新对话 3 — MCP Server + 30 题离线评测 + Docker Compose 一键部署**
   - 落地 `mcp_server/store_mcp.py` 并测通 MCP 工具调用；
   - 编写 `eval/store_eval_30.json` 与 `eval/run_eval.py` 跑出真实评测数据并接入 `/eval` 页面；
   - 落地 `Dockerfile` 与 `docker-compose.yml`（MySQL + Redis + Backend + Frontend）一键启动验收；
   - 完善 `README.md` 并推送至你的 GitHub 新仓库 `xuleiyu58-stack/smart-store-agent`，将真实评测指标更新回简历。
