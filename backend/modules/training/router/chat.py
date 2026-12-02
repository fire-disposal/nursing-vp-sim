"""A durable conversation command shared by every training form.

The student message is committed before inference. A complete patient reply and
its disclosed facts are committed together. No database transaction is held
while Pi runs, and the same request ID replays its durable outcome.
"""

import asyncio
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from core.budget import assert_within_budget
from core.database import get_db
from core.exceptions import ValidationError
from core.rate_limits import check_chat_limit
from core.security import get_current_user
from core.statuses import TrainingStatus
from models import Case, Message, TrainingRecord, User
from modules.training.patient_turn import PatientTurn, run_patient_turn
from modules.training.session.finalize import is_patient_walkout_ended
from modules.training.timing import is_training_overdue
from modules.training.turns import (
    CODE_TURN_CONFLICT,
    CODE_TURN_IN_PROGRESS,
    CODE_TURN_SUPERSEDED,
    ERROR_INCOMPLETE,
    TurnClaim,
    TurnConflict,
    TurnStatus,
    begin_turn,
    message_content,
)
from modules.training.workflows import workflow_for_record
from schemas import ChatMessageRequest, ChatMessageResponse

router = APIRouter(prefix="/api/chat", tags=["对话"])


def _replay(db: Session, claim: TurnClaim) -> ChatMessageResponse | None:
    if not claim.replayed:
        return None
    if claim.status == TurnStatus.COMPLETED:
        content = message_content(db, claim.patient_message_id)
        if content is not None:
            return ChatMessageResponse(
                role="patient", content=content, operation={"replayed": True, **claim.replay_payload}
            )
        code, message = CODE_TURN_SUPERSEDED, "该回合的回复已不存在，无法回放"
    elif claim.status == TurnStatus.FAILED:
        code, message = claim.error_code or ERROR_INCOMPLETE, claim.error_message or "上一回合未完成"
    else:
        code, message = CODE_TURN_IN_PROGRESS, "同一请求仍在生成中，请稍候"
    raise HTTPException(
        status_code=409,
        detail={"code": code, "message": message, "replayed": True, **claim.replay_payload},
    )


async def _until_disconnect(request: Request) -> None:
    while True:
        if (await request.receive())["type"] == "http.disconnect":
            return


async def _while_connected(request: Request, work: asyncio.Task[ChatMessageResponse]) -> ChatMessageResponse:
    disconnected = asyncio.create_task(_until_disconnect(request))
    try:
        done, _ = await asyncio.wait({work, disconnected}, return_when=asyncio.FIRST_COMPLETED)
        if work in done:
            return await work
        work.cancel()
        await asyncio.gather(work, return_exceptions=True)
        raise HTTPException(status_code=499, detail="客户端已断开，本轮生成已取消")
    finally:
        disconnected.cancel()
        if not work.done():
            work.cancel()
        await asyncio.gather(work, disconnected, return_exceptions=True)


@router.post("/{record_id}/message", response_model=ChatMessageResponse)
async def send_message(
    record_id: int,
    req: ChatMessageRequest,
    request: Request,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    record = db.get(TrainingRecord, record_id)
    if record is None:
        raise HTTPException(status_code=404, detail="训练记录不存在")
    if record.user_id != current_user.id:
        raise HTTPException(status_code=403, detail="只能在自己训练中发送消息")
    if record.status != TrainingStatus.IN_PROGRESS:
        raise HTTPException(status_code=400, detail="训练已结束")
    if is_training_overdue(record):
        raise HTTPException(status_code=409, detail="训练已超时，无法继续对话")
    if is_patient_walkout_ended(record):
        raise HTTPException(status_code=409, detail="患者已中止本次访谈，无法继续对话")
    assert_within_budget(db, current_user, "llm")
    await check_chat_limit(current_user.id, request)

    case = db.get(Case, record.case_id)
    case_snapshot = record.case_snapshot or (case.case_data if case else {}) or {}
    runtime_state = record.runtime_state or {}
    workflow_id, case_id, user_id = workflow_for_record(record).id, record.case_id, current_user.id
    # Plain values survive commit without reopening an ORM transaction. Pi alone
    # decides which complete rounds fit its selected model's context window.
    rows = (
        db.query(Message.id, Message.role, Message.content)
        .filter(Message.record_id == record_id)
        .order_by(Message.created_at, Message.id)
        .all()
    )
    try:
        claim = begin_turn(db, record=record, request_id=req.request_id, content=req.content)
    except TurnConflict as exc:
        raise HTTPException(status_code=409, detail={"code": CODE_TURN_CONFLICT, "message": str(exc)}) from exc
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail=exc.detail) from exc
    replay = _replay(db, claim)
    if replay is not None:
        return replay
    text = message_content(db, claim.student_message_id) if claim.resumed else req.content
    turn = PatientTurn(
        record_id=record_id,
        case_id=case_id,
        user_id=user_id,
        workflow_id=workflow_id,
        case_snapshot=case_snapshot,
        runtime_state=runtime_state,
        history=[{"role": row.role, "content": row.content} for row in rows if row.id != claim.student_message_id],
        student_input=text or req.content,
        claim=claim,
    )
    db.commit()
    work = asyncio.create_task(run_patient_turn(turn, db=db, app_state=request.app.state))
    return await _while_connected(request, work)
