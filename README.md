# nursing-vp-sim

面向护理学生的虚拟患者练习：与患者交流、获取证据、完成护理任务，再根据具体记录复盘。

病史采集与证据训练共用 Pi 患者核心和一个会话界面，保留不同的病例行为与评价。取舍见
[2026-12-02 改革决策](docs/practice-reset-20261202.md)。独立通用 QA 已退役。

## 本地开发

需要 Node.js（版本见 `.nvmrc`）、项目指定版本的 pnpm、uv、PostgreSQL。
生产使用 PostgreSQL 15；Python 版本与依赖分别由 `backend/pyproject.toml`、`backend/uv.lock` 管理。

```bash
pnpm install --frozen-lockfile
cd backend && uv sync --frozen && cd ..
cp .env.example .env
```

在 `.env` 填写本地 `DATABASE_URL`、`JWT_SECRET_KEY`、`FERNET_KEY` 和使用的模型密钥。
创建对应的本地数据库后，先运行迁移，再启动：

```bash
pnpm db:migrate
pnpm dev
```

后端 `:8000`，前端 `:3000`，内部 Pi 服务 `:3001`。`pnpm dev` 一起启动三个进程。
启动会按配置 seed 测试账号与病例；`SKIP_SEED=1` 可跳过。
**启动不自动建表或迁移。** 完整环境步骤见 [onboarding](docs/onboarding.md)。

## 免费自检

```bash
pnpm check
pnpm test:frontend
pnpm test:agent
TEST_DB_URL=postgresql://postgres:postgres@localhost:5432/nursing_test pnpm test:backend
```

后端测试需要独立 PostgreSQL 测试库，测试夹具会重建该库的全部模型表。库名须含 `test`；
不要把开发或生产连接放进 `TEST_DB_URL`。这些检查不调用真实模型或语音服务。
修改 API 或权限后运行 `pnpm api:update`，生成文件不手改。

## 外部运行约束

- 单个生产实例：[iomt.205716.xyz](https://iomt.205716.xyz)。没有 staging。
- 发布通过 `pnpm run tag` 推送版本 tag 并触发部署；这是真实生产操作。
- 语音需要火山 ASR/TTS 配置、开通与余额。未配置时依可用设备能力降级。
- 自动测试不能证明真实模型、语音体验或教学效果；系统运行时由人试用。
- 评分量尺、教师复核与跨病例统计的使用边界见 [LLM 与评分](docs/llm.md)。

## 文档

- [开发约定](AGENTS.md)与[贡献流程](CONTRIBUTING.md)
- [架构取舍](docs/architecture.md)
- [数据库与迁移](docs/database.md)
- [运维](docs/operations.md)
- [文档总览](docs/README.md)
