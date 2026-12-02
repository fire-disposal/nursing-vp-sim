import os
import sys

from alembic import context
from sqlalchemy import engine_from_config, pool

# 确保 backend 目录在 sys.path 中
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import models  # noqa: F401 — 确保所有表定义被注册到 Base.metadata
from core.config import DATABASE_URL, ENV
from core.database import Base

config = context.config
config.set_main_option("sqlalchemy.url", DATABASE_URL.replace("postgresql://", "postgresql+psycopg://", 1))

# fileConfig 会覆盖应用日志配置，禁用
# if config.config_file_name is not None:
#     fileConfig(config.config_file_name)

target_metadata = Base.metadata


def include_object(obj, name, type_, reflected, compare_to):
    # c5a8e1f3d7b2 的降级依赖这张表精确恢复 platform 授予。它由迁移维护，
    # 不属于运行时 ORM；只排除这一张辅助表，其他未建模对象仍须暴露漂移。
    return not (type_ == "table" and name == "persona_platform_merge_log" and reflected and compare_to is None)


def run_migrations_offline():
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        include_object=include_object,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online():
    if ENV == "production":
        connectable = engine_from_config(
            config.get_section(config.config_ini_section, {}),
            prefix="sqlalchemy.",
            poolclass=pool.NullPool,
            # 迁移连接与应用同口径：显式固定时区（DDL/数据迁移里的 now()、AT TIME ZONE
            # 解释必须与应用一致），并给锁超时 —— 拿不到 ACCESS EXCLUSIVE 锁时快速失败，
            # 而不是把生产挂住（2026-09-26 时区对齐；单条迁移需要更长锁时可自行 SET 覆盖）。
            connect_args={"options": "-c timezone=Asia/Shanghai -c lock_timeout=10000"},
        )
    else:
        from core.database import engine

        connectable = engine

    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata, include_object=include_object)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
