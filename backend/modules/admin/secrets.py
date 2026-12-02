"""API 档案 CRUD — router + service."""

from __future__ import annotations

import logging
import re
import time
from typing import TYPE_CHECKING, Annotated

import httpx
from fastapi import APIRouter, Depends, Request

if TYPE_CHECKING:
    from sqlalchemy.orm import Session


from core.audit import (
    ACTION_SECRET_CREATED,
    ACTION_SECRET_DELETED,
    ACTION_SECRET_UPDATED,
    TARGET_TYPE_SECRET,
    record,
)
from core.deps import DbSession
from core.exceptions import ConflictError, ValidationError
from core.security import require_permission
from core.unit_of_work import unit_of_work
from infra.llm import get_env_fallback_state
from models import ApiSecret, LLMCallLog, User
from schemas import (
    ApiSecretCreate,
    ApiSecretResponse,
    ApiSecretUpdate,
    DeleteResponse,
    FallbackStateResponse,
    OkResponse,
    SecretCreateResponse,
    TestAllResultsResponse,
)

log = logging.getLogger(__name__)


class ApiSecretService:
    def __init__(self, db: Session):
        self.db = db

    def list_all(self) -> list[ApiSecret]:
        return self.db.query(ApiSecret).order_by(ApiSecret.created_at.desc()).all()

    def list_for_admin(self) -> list[dict]:
        secrets = self.db.query(ApiSecret).order_by(ApiSecret.created_at.desc()).all()
        result = []
        for s in secrets:
            result.append(
                {
                    "id": s.id,
                    "label": s.label,
                    "provider": s.provider,
                    "key_suffix": s.api_key[-4:] if s.api_key and len(s.api_key) >= 4 else "****",
                    "base_url": s.base_url or "",
                    "status": s.status,
                    "degraded_reason": s.degraded_reason,
                    "degraded_until": s.degraded_until,
                    "price_input_per_1m": float(s.price_input_per_1m),
                    "price_output_per_1m": float(s.price_output_per_1m),
                    "monthly_cost_limit": float(s.monthly_cost_limit) if s.monthly_cost_limit else None,
                    "call_count_today": s.call_count_today or 0,
                    "total_tokens_today": s.total_tokens_today or 0,
                    "total_cost_today": float(s.total_cost_today or 0),
                    "monthly_cost_used": float(s.monthly_cost_used or 0),
                    "priority": s.priority or 0,
                    "model_override": s.model_override,
                    "last_used_at": s.last_used_at,
                    "created_at": s.created_at,
                    "updated_at": s.updated_at,
                }
            )
        return result

    def create(self, data: dict, *, request: Request | None = None) -> dict:
        if data.get("base_url") and not re.match(r"^https?://", data["base_url"]):
            raise ValidationError("base_url 必须以 http:// 或 https:// 开头")

        raw_key = data.get("raw_key", "")
        if data.get("provider", "deepseek") != "deepseek" and not (data.get("model_override") or "").strip():
            raise ValidationError("请选择该供应商的模型 ID")
        for existing in self.db.query(ApiSecret).all():
            if existing.api_key == raw_key:
                raise ConflictError("该 API Key 已存在，请勿重复添加")

        with unit_of_work(self.db, conflict_detail="创建密钥失败"):
            s = ApiSecret(
                label=data["label"],
                provider=data.get("provider", "deepseek"),
                api_key=raw_key,
                base_url=data.get("base_url") or "",
                price_input_per_1m=data.get("price_input_per_1m", 0),
                price_output_per_1m=data.get("price_output_per_1m", 0),
                monthly_cost_limit=data.get("monthly_cost_limit"),
                priority=data.get("priority", 0),
                model_override=data.get("model_override"),
            )
            self.db.add(s)
            self.db.flush()
            # 只记元信息（label/base_url/优先级等）：**密钥明文绝不进审计 payload**
            record(
                self.db,
                action=ACTION_SECRET_CREATED,
                target_type=TARGET_TYPE_SECRET,
                target_id=s.id,
                target_label=s.label,
                request=request,
                payload={"label": s.label, "base_url": s.base_url, "key_suffix": (raw_key or "")[-4:]},
            )
        self.db.refresh(s)
        return {"id": s.id, "key_suffix": s.api_key[-4:] if s.api_key and len(s.api_key) >= 4 else "****"}

    def update(self, secret_id: int, data: dict, *, request: Request | None = None) -> None:
        s = self.db.query(ApiSecret).filter(ApiSecret.id == secret_id).first()
        if not s:
            raise ValidationError("密钥不存在")
        provider = data.get("provider") or s.provider
        model = data.get("model_override", s.model_override)
        if provider != "deepseek" and not (model or "").strip():
            raise ValidationError("请选择该供应商的模型 ID")
        if data.get("base_url") and not re.match(r"^https?://", data["base_url"]):
            raise ValidationError("base_url 必须以 http:// 或 https:// 开头")
        with unit_of_work(self.db, conflict_detail="更新密钥失败"):
            editable = (
                "label",
                "provider",
                "base_url",
                "price_input_per_1m",
                "price_output_per_1m",
                "monthly_cost_limit",
                "priority",
                "model_override",
            )
            changed: dict[str, dict[str, object]] = {}
            for field in editable:
                val = data.get(field)
                if (
                    field in data
                    and (val is not None or field in {"monthly_cost_limit", "model_override"})
                    and getattr(s, field) != val
                ):
                    changed[field] = {"before": getattr(s, field), "after": val}
                    setattr(s, field, val)
            if changed:
                record(
                    self.db,
                    action=ACTION_SECRET_UPDATED,
                    target_type=TARGET_TYPE_SECRET,
                    target_id=s.id,
                    target_label=s.label,
                    request=request,
                    payload={"changes": changed},
                )

    def delete(self, secret_id: int, *, request: Request | None = None) -> None:
        s = self.db.query(ApiSecret).filter(ApiSecret.id == secret_id).first()
        if not s:
            raise ValidationError("密钥不存在")

        with unit_of_work(self.db, conflict_detail="删除密钥失败"):
            self.db.query(LLMCallLog).filter(LLMCallLog.secret_id == secret_id).update(
                {LLMCallLog.secret_id: None}, synchronize_session=False
            )
            record(
                self.db,
                action=ACTION_SECRET_DELETED,
                target_type=TARGET_TYPE_SECRET,
                target_id=s.id,
                target_label=s.label,
                request=request,
                payload={"label": s.label},
            )
            self.db.delete(s)
            self.db.flush()


router = APIRouter(prefix="", tags=["API管理"])

_Manager = Annotated[User, Depends(require_permission("api_manage"))]


# ── ApiSecret CRUD ──


@router.get("/secrets", response_model=list[ApiSecretResponse])
def list_secrets(current_user: _Manager, db: DbSession):
    return ApiSecretService(db).list_for_admin()


@router.post("/secrets", status_code=201, response_model=SecretCreateResponse)
async def create_secret(data: ApiSecretCreate, current_user: _Manager, db: DbSession, request: Request):
    created = ApiSecretService(db).create(data.model_dump(), request=request)
    await request.app.state.llm_router.load_from_db()
    return created


@router.put("/secrets/{secret_id}", response_model=OkResponse)
async def update_secret(
    secret_id: int,
    data: ApiSecretUpdate,
    request: Request,
    current_user: _Manager,
    db: DbSession,
):
    ApiSecretService(db).update(secret_id, data.model_dump(exclude_unset=True), request=request)
    await request.app.state.llm_router.load_from_db()
    return {"ok": True}


@router.delete("/secrets/{secret_id}", response_model=DeleteResponse)
async def delete_secret(
    secret_id: int,
    request: Request,
    current_user: _Manager,
    db: DbSession,
):
    ApiSecretService(db).delete(secret_id, request=request)
    await request.app.state.llm_router.load_from_db()
    return {"ok": True}


# ── Secret Testing ──


async def _test_secret(secret, client: httpx.AsyncClient, timeout: float = 10) -> dict:
    api_key = secret.api_key
    provider = getattr(secret, "provider", None) or "deepseek"
    defaults = {
        "deepseek": "https://api.deepseek.com",
        "openai": "https://api.openai.com",
        "anthropic": "https://api.anthropic.com",
        "google": "https://generativelanguage.googleapis.com",
    }
    base_url = (secret.base_url or defaults[provider]).rstrip("/")
    api_version = "v1beta" if provider == "google" else "v1"
    url = base_url if base_url.endswith(("/v1", "/v1beta")) else f"{base_url}/{api_version}"
    headers = {"Authorization": f"Bearer {api_key}"}
    if provider == "anthropic":
        headers = {"x-api-key": api_key, "anthropic-version": "2023-06-01"}
    elif provider == "google":
        headers = {"x-goog-api-key": api_key}
    try:
        t0 = time.monotonic()
        resp = await client.get(
            f"{url}/models",
            headers=headers,
            timeout=timeout,
        )
        latency = int((time.monotonic() - t0) * 1000)
        return {
            "base_url": base_url,
            "ok": resp.is_success,
            "status_code": resp.status_code,
            "latency_ms": latency,
        }
    except httpx.HTTPError:
        return {"base_url": base_url, "ok": False, "error": "无法连接模型目录接口"}


@router.post("/secrets/test-all", response_model=TestAllResultsResponse)
async def test_all_secrets(current_user: _Manager, db: DbSession):
    secrets = db.query(ApiSecret).all()
    async with httpx.AsyncClient(timeout=httpx.Timeout(8)) as client:
        results = [await _test_secret(s, client) for s in secrets]
    return {"results": results}


# ── Env Fallback ──


@router.get("/fallback", response_model=FallbackStateResponse)
async def get_env_fallback(current_user: _Manager):
    return await get_env_fallback_state()
