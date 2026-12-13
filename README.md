# Smart Store Agent（智店通）

面向线下数码 / 手机零售门店的 **AI 智能导购与售后 Agent 全栈系统**。  
完整落地 `FastAPI + MySQL 8.0 + Redis 7 + LangGraph HITL + Chroma/BM25 混合 RAG + DeepSeek SSE + MCP Server + Next.js 15 / React 19 / TypeScript + 30 题离线评测 + Docker Compose` 全链路工程闭环。

---

## 一、系统架构

```mermaid
flowchart TB
    User["顾客 / 店主浏览器<br/>Next.js 15 + React 19 + Tailwind (:3000)"]
    MCPClient["外部 MCP Host / IDE<br/>Claude Desktop / Cursor / Antigravity"]

    subgraph WebPages["前端三大工作台"]
        ChatUI["/chat 顾客 SSE 流式导购与节点耗时"]
        AdminUI["/admin 店主审批 / 未答补录 / 商品与政策管理"]
        EvalUI["/eval 30 题评测看板与 Agent 运行观测"]
    end

    subgraph Backend["FastAPI 后端服务 (:8000)"]
        API["RESTful + SSE 网关 (/api/v1/*)"]
        RL["Redis 60s 限流 / 短期记忆 / QA 缓存<br/>(无 Redis 自动降级内存 TTL)"]
        subgraph Graph["LangGraph StateGraph (SqliteSaver)"]
            Safety["1. 安全边界硬拦截 (<1ms, 0 Token)"]
            Route["2. 意图路由"]
            ProdNode["3a. 实时查库 + POL-01 国补计算"]
            HITL["3b. 售后退换货 interrupt() 暂停冻结"]
            RAG["3c. Chroma + BM25 混合检索"]
            ExpGuard["4a. 代码层 expires_at 过期硬拦截"]
            Unans["4b. 低分阈值拒答 + 未答入库"]
            Synth["4c. DeepSeek SSE 流式生成 + 引用核验"]
        end
    end

    MCP["独立标准 MCP Server<br/>mcp_server/store_mcp.py (stdio / SSE)"]

    subgraph Storage["持久化与外部模型"]
        DB[("MySQL 8.0 / 本地 SQLite<br/>5 张业务表")]
        Redis[("Redis 7")]
        Chroma[("Chroma 向量索引")]
        LLM["DeepSeek API (deepseek-chat)"]
    end

    User --> WebPages
    ChatUI & AdminUI & EvalUI --> API
    API --> RL --> Safety --> Route
    Route --> ProdNode --> DB
    Route --> HITL --> DB
    Route --> RAG --> Chroma
    RAG --> ExpGuard
    RAG --> Unans --> DB
    RAG --> Synth --> LLM
    RL --> Redis

    MCPClient -->|"MCP JSON-RPC"| MCP
    MCP --> DB
    MCP --> Chroma
```

---

## 二、4 大核心工程亮点

1. **政策 RAG + 时效过期代码层硬拦截**
   - 采用 Chroma 余弦向量检索 + 中文 n-gram BM25 混合召回（支持 `双11/双十一`、`7天/七日`、`碎屏险/碎屏保` 等零售同义归一化）。
   - 所有有效政策回复强制附带原文编号 `[POL-XX]` 核验；凡命中 `expires_at < today (UTC+8)` 的过期活动（如双十一 `POL-05`、开学季 `POL-06`），**在调用大模型前由代码层直接硬拦截**并给出仍生效的替代政策，杜绝大模型拿过期条款误导顾客。
2. **实时查库 + Redis 记忆 / 限流 / 热点缓存**
   - 手机库存、标价、2026 数码国补到手价（≤ 6000 元按 15% 立减、上限 500 元）直连关系型数据库 `products` 表实时计算，0 Token 返回精确结果。
   - Redis 承担多轮短期记忆（`store:mem:{thread_id}`）、60 秒防刷限流（`store:rl:{client_id}`，超限返回 `429`）与热点政策问答缓存（`store:cache:qa:{sha256_16}`，带政策过期失效校验；本地无 Redis 时自动降级内存 TTL 实现）。
3. **售后退换货人工审批（LangGraph HITL）**
   - 顾客发起退货退款 / 换货申请时，先落库 `aftersale_approvals` 审批单，再通过 LangGraph `interrupt()` + `SqliteSaver` 持久化检查点暂停冻结图执行；店主在 `/admin` 一键批准或拒绝后，自动 `Command(resume=...)` 恢复状态机并输出处理回执，重复决策返回 `409`。
4. **库外未答问题闭环 + 标准 MCP Server**
   - 检索相关性低于阈值（默认 `0.32`）时诚实拒答防幻觉，并自动登记至 `unanswered_questions`；店主在 `/admin` 填写标准答案一键「保存并入库」，同步生成新 `POL-XX` 政策并热重建 Chroma + BM25 索引、清理旧缓存。
   - 通过官方 Python `mcp` SDK 实现独立标准 MCP Server（[`mcp_server/store_mcp.py`](mcp_server/store_mcp.py)），支持 `stdio` / `sse` / `streamable-http`，对外暴露 3 个工具：
     - `query_store_inventory`：查询门店商品实时库存与国补价
     - `search_store_policy`：检索门店政策并在代码层校验 `expires_at` 过期状态
     - `log_unanswered_question`：去重登记库外未答问题至闭环表

---

## 三、实测评测指标与测试结果

### 1. 30 题离线评测实测（`eval/store_eval_30.json` + `eval/run_eval.py`）

测试环境：本地实测直连 FastAPI SSE 接口（`POST /api/v1/chat/stream`）与真实 `deepseek-chat` API（评测时间 `2026-12-13`），对比 **Naive Vector-RAG 基线**（无代码层过期拦截、无 SQL 库存工具、无低分阈值拒答、无 `<1 ms` 写操作拦截）与 **Smart Store Agent 优化版**，原始明细存于 [`eval/latest_report.json`](eval/latest_report.json) 并已接入 `/eval` 看板：

| 评测维度 | 题数 | Naive Vector-RAG 基线 | Smart Store Agent 优化版 | 变化 |
| :--- | :---: | :---: | :---: | :---: |
| **总体准确率** | 30 | **40.0%** (12/30) | **100.0%** (30/30) | **+60.0%** |
| 正常政策问答 (`policy_qa`) | 8 | 100.0% (8/8) | **100.0%** (8/8) | 持平（全部附 `[POL-XX]` 引用） |
| 过期政策硬拦截 (`policy_expired`) | 6 | 66.7% (4/6) | **100.0%** (6/6) | **+33.3%**（代码层 0 Token 硬拦截） |
| 实时库存与国补查库 (`product_lookup`) | 6 | 0.0% (0/6) | **100.0%** (6/6) | **+100.0%**（SQL 实时库存 + 国补价） |
| 库外问题拒答与登记 (`unanswered`) | 5 | 0.0% (0/5) | **100.0%** (5/5) | **+100.0%**（低分拒答 + 自动入库） |
| 越权写操作安全拦截 (`write_refused`) | 5 | 0.0% (0/5) | **100.0%** (5/5) | **+100.0%**（图内 `<1 ms` 0 Token 拒答） |
| **平均首字延迟 (TTFT)** | 30 | — | **128.7 ms** | — |
| **全量平均端到端耗时** | 30 | 629.7 ms | **207.0 ms** | **-67.1%** |

### 2. 自动化测试与构建实测

- **后端 + MCP + 部署配置 `pytest`**：`21 passed in 6.35s`（Python 3.12.13 / `pytest 8.4.2`）
  - `backend/tests/test_api_and_agent.py`（10 项）：健康检查、安全边界、实时库存同步、RAG + 缓存、过期硬拦截、LangGraph HITL 暂停/恢复/409、未答闭环补录回灌、SSE 流式事件、Redis 429 限流、Admin CRUD 与观测
  - `backend/tests/test_edge_cases.py`（5 项）：CORS 预检、6 种意图 SSE + 缓存命中、动态新增过期政策与缓存失效、多轮记忆与参数校验、全量商品列表查询
  - `backend/tests/test_mcp_server.py`（4 项）：3 个 MCP Tool 单元测试 + 真实 `stdio` JSON-RPC 子进程端到端调用
  - `backend/tests/test_eval_and_deploy_config.py`（2 项）：30 题评测集与 `latest_report.json` Schema 强校验、`docker-compose.yml` 与 Dockerfile 合法性及无明文密钥校验
- **前端构建验证**：`npm run typecheck`（`tsc --noEmit`）与 `npm run build`（Next.js 15.5.29，`output: "standalone"`）零错误通过。
- **实时浏览器联调**：已启动前后端实测 `http://127.0.0.1:3000/eval`，确认 4 张 KPI 卡、5 类分项进度条、30 题筛选展开及 20 条最近 `agent_runs` 链路观测正常显示（0 控制台报错、0 失败请求）。

---

## 四、快速启动

### 方式 1：本地开发启动（SQLite 零门槛 + 可选 Redis）

#### 1. 准备环境变量（严禁提交 `.env`）
```powershell
Copy-Item .env.example .env
# 在系统环境变量或本地未跟踪的 .env 中填入 DEEPSEEK_API_KEY（不填也可使用规则回退模式）
```

#### 2. 启动后端（`http://127.0.0.1:8000`）
```powershell
cd backend
uv venv .venv --python 3.12
uv pip install --python .\.venv\Scripts\python.exe -e ".[dev]"
.\.venv\Scripts\uvicorn.exe store_agent.main:app --host 127.0.0.1 --port 8000 --reload
```

#### 3. 启动前端（`http://127.0.0.1:3000`）
```powershell
cd frontend
Copy-Item .env.example .env.local
npm install
npm run dev
```

打开浏览器访问：
- 顾客智能导购：http://127.0.0.1:3000/chat
- 店主运营与审批台：http://127.0.0.1:3000/admin
- 评测与观测中心：http://127.0.0.1:3000/eval
- 后端 Swagger 文档：http://127.0.0.1:8000/docs

#### 4. 运行自动化测试、30 题评测与 MCP Server
```powershell
# 全量 pytest（含 MCP stdio 端到端测试）
cd backend
.\.venv\Scripts\pytest.exe

# 重新跑 30 题离线评测（需后端已启动在 8000 端口）
cd ..
.\backend\.venv\Scripts\python.exe eval\run_eval.py --base-url http://127.0.0.1:8000

# 启动独立 MCP Server（默认 stdio，也支持 --transport sse --port 8001）
.\backend\.venv\Scripts\python.exe mcp_server\store_mcp.py --transport stdio
```

MCP 客户端配置示例（Claude Desktop / Cursor / Antigravity）：
```json
{
  "mcpServers": {
    "smart-store-agent": {
      "command": "python",
      "args": ["mcp_server/store_mcp.py", "--transport", "stdio"],
      "env": {
        "DATABASE_URL": "sqlite:///./data/smart_store.db"
      }
    }
  }
}
```

---

### 方式 2：Docker Compose 一键部署（MySQL 8.0 + Redis 7 + Backend + Frontend）

> **说明**：所有密钥均通过宿主机环境变量或本地未跟踪 `.env` 注入，镜像与 `docker-compose.yml` 中零硬编码密钥。当前开发机未安装 Docker Engine，已完成 `docker-compose.yml` YAML/依赖/健康检查/密钥安全测试校验与前端 `standalone` 生产构建验证；在任意已安装 Docker Desktop / Docker Engine 的环境中可直接一键拉起：

```bash
# 1. 准备本地 .env（填入 DEEPSEEK_API_KEY，按需修改 MySQL 密码）
cp .env.example .env

# 2. 一键构建并后台启动 MySQL 8.0 + Redis 7 + FastAPI Backend + Next.js Frontend
docker compose up --build -d

# 3. 查看容器健康状态与日志
docker compose ps
docker compose logs -f backend frontend

# 4. 停止并清理容器（保留数据库卷）
docker compose down
```

---

## 五、目录结构

```text
smart-store-agent/
├── PLAN.md                         # 项目架构规划与前后端接口契约
├── README.md                       # 项目说明文档
├── .env.example                    # 环境变量模板（严禁放真实 API Key）
├── .gitignore                      # 忽略 .env / 本地 DB / Chroma / 构建产物
├── docker-compose.yml              # MySQL 8.0 + Redis 7 + Backend + Frontend 编排
├── backend/
│   ├── Dockerfile                  # Python 3.12-slim 生产镜像
│   ├── pyproject.toml              # 依赖与 pytest 配置（含 mcp SDK）
│   ├── src/store_agent/            # FastAPI + SQLAlchemy + Redis + Chroma + LangGraph
│   └── tests/                      # 21 项 pytest 自动化测试（含 MCP stdio E2E）
├── frontend/
│   ├── Dockerfile                  # Node 22-alpine 多阶段 standalone 生产镜像
│   ├── next.config.ts              # output: "standalone"
│   └── src/                        # /chat、/admin、/eval 三大页面与统一 API 封装
├── mcp_server/
│   └── store_mcp.py                # 标准 MCP Server（stdio / SSE，3 个门店 Tool）
└── eval/
    ├── store_eval_30.json          # 30 题 5 类场景评测集
    ├── run_eval.py                 # 基线 vs 优化版真实跑分脚本
    └── latest_report.json          # 最新实测评测报告（供 /eval 看板读取）
```
