# 本地开发与验证

## 环境

使用 `.nvmrc` 指定的 Node.js、`package.json` 指定的 pnpm，以及 uv。
`uv sync` 会选择项目要求的 Python。生产数据库版本是 PostgreSQL 15。

```bash
git clone git@github.com:fire-disposal/nursing-vp-sim.git
cd nursing-vp-sim
pnpm install --frozen-lockfile
cd backend && uv sync --frozen && cd ..
cp .env.example .env
```

根目录安装已经包含 frontend 与 agent-runtime workspace，不需要分别安装。
在 `.env` 设置本地数据库连接、JWT/加密密钥及模型配置。开发数据库与测试数据库分别创建：

```bash
createdb -U postgres vptest
createdb -U postgres nursing_test
```

例如本地连接为 `postgresql://postgres:postgres@localhost:5432/vptest`。
先 `pnpm db:migrate`，再 `pnpm dev`；后端只检查 schema，不会自动迁移。
账号初始化使用 `.env` 配置的种子密码；`SKIP_SEED=1` 可关闭初始化。

`pnpm dev` 同时启动前端、Python 后端和 Pi 患者服务。后端默认连接
`AGENT_RUNTIME_URL=http://localhost:3001`；生产 Compose 使用内部 `agent-runtime:3001`。
可分别运行 `pnpm dev:frontend`、`pnpm dev:backend`、`pnpm dev:agent`。

在管理端 API 档案选择供应商和模型。患者默认 DeepSeek 模型为 `deepseek-flash`，
其他供应商须填写 Pi 固定版本目录中的模型 ID；未知 ID 会明确失败。Base URL 留空使用供应商默认。
DeepSeek 环境变量仅是可选兜底，已有数据库凭证时不要求填写。
患者支持原生 DeepSeek、OpenAI、Anthropic、Google；旧评分、病例生成和电话仍使用 DeepSeek。
非 DeepSeek 成本按填写的人民币单价估算，Pi 的美元估值不会直接混进人民币预算。

## 验证

```bash
pnpm check
pnpm test:frontend
pnpm test:agent
TEST_DB_URL=postgresql://postgres:postgres@localhost:5432/nursing_test pnpm test:backend
```

后端 pytest 的 session 夹具会先 drop/create 全部模型表，必须使用可丢弃的独立测试库，
且库名包含 `test`。即使只选纯逻辑用例，默认加载这份夹具也需要 PostgreSQL。
测试使用假的模型调用，不需要为了自检调用真实 LLM。
Pi 测试使用官方 faux provider，验证真实 Agent 与 HTTP 取消，不需要模型密钥。

迁移在另一个可丢弃的空库验证 `upgrade head → downgrade base → upgrade head`，
不要在承载测试会话或业务数据的数据库上往返。

API 或权限变更后运行 `pnpm api:update`，提交生成的 OpenAPI、TypeScript 类型和权限清单。

## 常见环境问题

- `MantineProvider was not found` 且只有部分页面失败：在 frontend 运行 `pnpm dev:clean`，
  排除 Vite 依赖预打包缓存中的重复 context。
- HTTP 探针统一用 `localhost`，避免 Vite 的 IPv6 监听与后端 IPv4 监听不一致。
- 表不存在或迁移版本不匹配：检查连接目标，再对本地开发库运行 `pnpm db:migrate`。

## 提交与发布

提交格式与分支流程见 [CONTRIBUTING.md](../CONTRIBUTING.md)。
`pnpm run tag` 会推送 master 与版本 tag，并触发唯一生产实例的部署；没有可自主部署的测试服。
部署与回滚步骤见 [operations.md](operations.md)。
