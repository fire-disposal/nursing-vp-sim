# 贡献流程

## 分支与提交

以 master 为主干，使用短期 `feat/`、`fix/`、`refactor/` 或 `docs/` 分支。
提交格式为 `<emoji> <type>: <description>`，例如 `♻️ refactor: retire standalone QA`。
代码审查应围绕一个具体问题；完整删除功能时把依赖闭包放在同一个可验证改动中，避免留下一半入口。

根目录 `pnpm install` 会设置 `.husky/_`。提交时检查暂存内容、前后端类型与迁移约定；
推送时按现有工具条件检查迁移。检查命令以 `package.json` 和钩子脚本为准。

```bash
pnpm check
pnpm test:frontend
pnpm test:agent
TEST_DB_URL=postgresql://postgres:postgres@localhost:5432/nursing_test pnpm test:backend
```

测试库会被重建，环境准备见 [onboarding](docs/onboarding.md)。API/权限变动后运行 `pnpm api:update`。
测试与构建通过后推送分支并创建 PR；在 PR 中说明行为变化、删除范围和实际验证。

## 实验取舍

项目定位与 AI 工作约定见 [AGENTS.md](AGENTS.md)。优先把一个场景拿给人试。
重构允许行为变化；删除机制后一起清除失去消费者的字段、测试、界面文案与文档。
保留能证明实际稳定性问题的测试，避免为已退役功能维持旧预期。

## 发布

唯一生产实例为 `iomt.205716.xyz`，没有 staging。
`pnpm run tag` 会构建、推送 master 和版本 tag，并触发生产部署。
分支推送和创建 PR 属于代码协作；发布按用户明确的部署指令执行。
具体发布、备份与回滚步骤见 [operations](docs/operations.md)。
