# 数据库与迁移

生产使用 PostgreSQL 15；结构由 SQLAlchemy 模型与 Alembic 迁移共同管理。
开发和测试使用独立数据库。连接通过 `DATABASE_URL` 设置。

## 迁移

```bash
pnpm db:migration "描述结构变更"
pnpm db:migrate
pnpm db:check
```

结构迁移放 `backend/migrations/versions/ddl/`，禁止在其中使用 `op.execute()` 做数据操作。
数据迁移放 `data/`，写明 `# Manual override reason: data_only`。
已应用的历史迁移保留，新变更追加到单一 head。

启动只校验迁移版本；部署步骤显式执行升级。开发清空数据库后也必须重新执行迁移，
不能仅重启服务期待它补齐表结构。

测试在可丢弃的独立库进行；pytest 会先重建模型表。迁移往返使用另一个空库，
确认 `base → head → base → head`，以及本次迁移具体涉及的表、列和索引。

## 本轮训练收缩迁移

`r20261202qa01` 删除独立问答的 `qa_records` 与 `qa_sessions` 两张表。
`r20261202pi01` 为模型凭证新增 provider，既有凭证默认 DeepSeek。
`r20261202pi02` 在降级删除 provider 前停用非 DeepSeek 凭证，避免旧路由把密钥发往错误供应商；
再次升级后需要重新选择正确 provider，再手动启用，密钥本身不删除。
`r20261202db01` 清理五张已无运行消费者的 `st_*` 遗留表与 `scores.score_scale`，
并对齐既有模型声明的 assignment 外键与 LLM 日志索引。

删除功能的 downgrade 只能恢复结构，不能恢复已删除的问答、旧场景数据或 `score_scale` 的值。
旧问诊记录、研究问卷与当前评分字段不回写；历史情绪时间列按实际可空结构读取。
代码分支中的迁移不等于已经在生产执行。

`persona_platform_merge_log` 是历史权限迁移降级所需的证据表，继续保留；
Alembic 的 ORM 差异比较仅明确排除这一张迁移私有表，其他未建模对象仍会报告漂移。

## 已有写入约束的原因

`training_records.runtime_state` 是没有嵌套变更追踪的 JSONB。对嵌套内容的修改需要深拷贝；
跨耗时外部调用后写回还需重新读取并只修改当前操作拥有的键，避免覆盖并发查体或其他状态。

训练记录使用病例 revision 快照，以便作者修改病例后仍能解释既有记录。
训练后问卷按训练记录关联，训练前问卷按用户/模板/病例关联。
历史迁移 `c9a7e2f4b6d8` 的 downgrade 会删除评分后作答，才能恢复旧唯一约束；
完整迁移回滚始终只在可丢弃库验证。

列、外键、索引与完整实体关系以 `backend/models/` 和迁移为准，不再维护手写表清单和历史 ER 副本。
备份与真实环境恢复见 [operations.md](operations.md) 与 [backup-restore.md](ops/backup-restore.md)。
