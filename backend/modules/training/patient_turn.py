"""One patient turn for every training form; Pi runs the agent, Python owns facts."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Never

from fastapi import HTTPException

from infra.llm.client import CallContext
from infra.llm.pi_client import PURPOSE, PatientAgentError
from modules.training.clinical_reasoning.state import STATE_KEY, evidence_entry, findings_index, merge_state, seed_state
from modules.training.patient_ai.safety import (
    SAFETY_BLOCKED_CODE,
    SAFETY_BLOCKED_MESSAGE,
    inspect_configured_patient_reply,
)
from modules.training.patient_context import build_patient_context
from modules.training.session.state import patch_runtime_state
from modules.training.turns import TurnClaim, TurnCommitConflict, complete_turn, fail_turn
from schemas import ChatMessageResponse

log = logging.getLogger(__name__)

if TYPE_CHECKING:
    from sqlalchemy.orm import Session


@dataclass(frozen=True)
class PatientTurn:
    record_id: int
    case_id: int
    user_id: int
    workflow_id: str
    case_snapshot: dict
    runtime_state: dict
    history: list[dict[str, str]]
    student_input: str
    claim: TurnClaim


def disclosed_ids(payload: dict, allowed: frozenset[str]) -> list[str]:
    """Accept only declared patient-known facts anchored to the submitted reply."""
    ids = []
    for item in payload.get("disclosed_findings", []):
        if not isinstance(item, dict):
            continue
        fid, quote = item.get("id"), item.get("quote")
        if isinstance(fid, str) and fid in allowed and isinstance(quote, str) and quote.strip():
            if quote in payload["reply"] and fid not in ids:
                ids.append(fid)
    return ids


def _problem(db: Session, turn: PatientTurn, code: str, message: str, *, status_code: int = 503) -> Never:
    fail_turn(db, claim=turn.claim, error_code=code, error_message=message)
    raise HTTPException(status_code=status_code, detail={"code": code, "message": message, **turn.claim.replay_payload})


_AGENT_ERRORS = {
    "model_not_found": ("chat.model_not_found", "当前模型不在运行时目录中，请管理员修改 API 档案的模型 ID"),
    "context_budget_exceeded": (
        "chat.context_too_large",
        "病例与当前发言超出模型窗口，请缩短病例预设或选择更大窗口的模型",
    ),
    "invalid_response": ("chat.invalid_response", "模型没有提交完整的患者回复，本轮未完成"),
    "empty_reply": ("chat.llm_empty_reply", "模型返回了空的患者回复，本轮未完成"),
}


async def run_patient_turn(turn: PatientTurn, *, db: Session, app_state: Any) -> ChatMessageResponse:
    try:
        context = build_patient_context(
            case_snapshot=turn.case_snapshot,
            runtime_state=turn.runtime_state,
            history=turn.history,
            student_input=turn.student_input,
        )
        result = await app_state.patient_agent.run(
            turn_id=str(turn.claim.turn_id),
            system_prompt=context.system_prompt,
            messages=context.messages,
            thinking_level=context.thinking_level,
            ctx=CallContext(purpose=PURPOSE, user_id=turn.user_id, record_id=turn.record_id, case_id=turn.case_id),
        )
        if not isinstance(result, dict) or not isinstance(result.get("reply"), str) or not result["reply"].strip():
            raise PatientAgentError("empty_reply")
        reply = result["reply"].strip()
        ids = disclosed_ids(result, context.disclosable_finding_ids)
        if inspect_configured_patient_reply(reply, app_state) is not None:
            _problem(db, turn, SAFETY_BLOCKED_CODE, SAFETY_BLOCKED_MESSAGE)

        def attach_evidence(message) -> None:
            if turn.workflow_id != "clinical_reasoning" or not ids:
                return
            index = findings_index(turn.case_snapshot)
            evidence = [evidence_entry(index[fid], source="patient", message_id=message.id) for fid in ids]
            patch_runtime_state(
                db,
                turn.record_id,
                lambda current: {
                    STATE_KEY: merge_state(
                        base=seed_state(turn.case_snapshot, current.get(STATE_KEY)), evidence=evidence
                    )
                },
            )

        patient = complete_turn(db, claim=turn.claim, patient_content=reply, before_commit=attach_evidence)
        return ChatMessageResponse(
            role="patient",
            content=patient.content,
            operation={**turn.claim.replay_payload, "disclosed_finding_ids": ids},
        )
    except asyncio.CancelledError:
        db.rollback()
        fail_turn(
            db, claim=turn.claim, error_code="chat.turn_cancelled", error_message="本轮生成已取消，学生发言已保留"
        )
        raise
    except HTTPException:
        raise
    except TurnCommitConflict as exc:
        db.rollback()
        _problem(db, turn, exc.code, exc.message, status_code=409)
    except PatientAgentError as exc:
        code, message = _AGENT_ERRORS.get(
            exc.code, ("chat.llm_unavailable", "患者 Agent 未能完成本轮回复，学生发言已保留")
        )
        _problem(db, turn, code, message)
    except Exception:
        log.exception("Patient turn failed: record_id=%d turn_id=%d", turn.record_id, turn.claim.turn_id)
        db.rollback()
        _problem(db, turn, "chat.turn_failed", "本轮处理失败，学生发言已保留")
