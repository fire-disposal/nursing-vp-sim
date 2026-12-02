import json
import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import and_, case, func, literal, or_, select
from sqlalchemy.orm import Session, defer, joinedload

from core.database import get_db
from core.datetime_utils import parse_iso_datetime
from core.exceptions import AuthError, NotFoundError
from core.pagination import paginate
from core.security import get_current_user
from core.statuses import ScoringStatus, TrainingMode, TrainingStatus, normalize_training_mode
from core.tenant import Scope, TenantScope, require_school, school_name_map, visible_class
from models import (
    MEMBER_ROLE_STUDENT,
    Assignment,
    Case,
    CaseRevision,
    Class,
    ClassMembership,
    Score,
    ScoreReview,
    TrainingAction,
    TrainingRecord,
    TrainingSessionState,
    User,
)
from modules.cases.revisions import require_current_revision
from modules.questionnaires.response_service import count_pending_required
from modules.training.blueprint import guided_hints
from modules.training.clinical_reasoning.state import objectives_of, read_state
from modules.training.manifest import (
    ARTIFACT_DRAFT,
    ARTIFACT_SUBMITTED,
    ArtifactState,
    build_session_manifest,
)
from modules.training.pipeline.turn import TURN_KIND
from modules.training.practice import practice_options as build_practice_options
from modules.training.record_sorting import record_sort_expressions
from modules.training.scoring.engine import DEFAULT_RAW_MAX, _resolve_rubric
from modules.training.scoring.grade_policy import grade_view, score_source
from modules.training.scoring.grade_scope import grade_conditions, grade_expr
from modules.training.scoring.review_focus import build_review_focus, review_focus_note
from modules.training.scoring.validation import raw_view_from_display
from modules.training.session.finalize import terminal_reason
from modules.training.timing import DEFAULT_TIME_LIMIT_MINUTES
from modules.training.timing import remaining_seconds as compute_remaining_seconds
from modules.training.tools.nursing_record import get_nursing_record
from modules.training.workflows import workflow_for_record
from schemas import (
    PaginatedResponse,
    PatientPublicInfo,
    ScoreItem,
    ScoreReviewItem,
    TrainingRecordBrief,
    TrainingRecordDetail,
    TrainingRecordSummary,
)
from schemas.case_schema import normalize_gender
from schemas.training.records import ClinicalEventItem

from .session import (
    _load_nursing_record,
    _public_patient_info,
    _public_scene,
)

log = logging.getLogger(__name__)

router = APIRouter()


def _artifact_states(db: Session, record: TrainingRecord) -> dict[str, ArtifactState]:
    """持久化产物状态（draft/submitted）—— manifest 的唯一输入，前端不得自行推断。

    目前只有护理记录一种产物（``nursing_records`` 一训练一行、``submitted_at`` 是提交真值）；
    「病例是否启用该产物」由 manifest 自己解析，这里只报状态。
    """
    nr = get_nursing_record(db, record.id)
    if nr is None:
        return {}
    return {
        "nursing_record": ArtifactState(
            kind="nursing_record",
            state=ARTIFACT_SUBMITTED if nr.submitted_at else ARTIFACT_DRAFT,
            submitted_at=nr.submitted_at.isoformat() if nr.submitted_at else None,
            updated_at=nr.updated_at.isoformat() if nr.updated_at else None,
        )
    }


def _clinical_events(db: Session, record: TrainingRecord) -> list[ClinicalEventItem]:
    """只读回放成功操作；观察标签取已保存的公有证据，不回查隐藏病例。"""
    if record.workflow_id != "clinical_reasoning":
        return []

    observed_labels = {
        item.get("finding_id"): item.get("label") for item in read_state(record.runtime_state)["evidence"]
    }
    action_labels = {item.get("id"): item.get("label") for item in objectives_of(record.case_snapshot)["must_act"]}
    actions = (
        db.query(TrainingAction)
        .filter(TrainingAction.record_id == record.id, TrainingAction.kind == "clinical_judgment")
        .order_by(TrainingAction.created_at.asc(), TrainingAction.id.asc())
        .all()
    )
    events: list[ClinicalEventItem] = []
    for action in actions:
        params = action.input or {}
        finding_id = str(params.get("finding_id") or "")
        objective_id = str(params.get("objective_id") or "")
        # 旧行不保存 command；没有目标或同时带两种目标时不猜测发生了哪种动作。
        if bool(finding_id) == bool(objective_id):
            continue
        if finding_id:
            result_state = ((action.result or {}).get("data") or {}).get("state")
            saved_labels = {item.get("finding_id"): item.get("label") for item in read_state(result_state)["evidence"]}
            label = saved_labels.get(finding_id) or observed_labels.get(finding_id)
            kind = "observe"
            target_id = finding_id
        else:
            label = action_labels.get(objective_id)
            kind = "act"
            target_id = objective_id
        if not isinstance(label, str) or not label.strip():
            continue
        events.append(
            ClinicalEventItem(
                id=action.id,
                kind=kind,
                target_id=target_id,
                label=label,
                created_at=action.created_at,
            )
        )
    return events


#: 训练中隐藏病例身份时对外的占位文案；搜索框按同一套文案匹配（见下方 search 过滤）
BLIND_BOX_PLACEHOLDER = "盲盒训练"
HIDDEN_CASE_PLACEHOLDER = "隐藏病例练习"


def _hidden_case(record: TrainingRecord) -> str | None:
    """训练期间隐藏病例身份的占位文案；未隐藏或已结束返回 None。

    触发源二选一：自主盲盒（mode=blind_box，随机病例）或作业隐藏开关
    （behavior.hide_case_info，教师指定病例）。结束后揭示以便复盘。
    """
    behavior = (record.practice_snapshot or {}).get("behavior", {}) or {}
    mode = normalize_training_mode(behavior.get("mode"))
    if mode == TrainingMode.BLIND_BOX.value:
        placeholder = BLIND_BOX_PLACEHOLDER
    elif bool(behavior.get("hide_case_info")):
        placeholder = HIDDEN_CASE_PLACEHOLDER
    else:
        return None
    return placeholder if record.status == TrainingStatus.IN_PROGRESS else None


@dataclass
class RecordFilters:
    """训练记录列表 / 集合统计的筛选（唯一事实来源）。

    以 `Depends()` 注入：`/records` 与 `/records/summary` 拿到同一份参数定义，
    所以"数字"与"它下钻的列表"由构造保证一致 —— 新增一个筛选只加一处。
    """

    student_name: Annotated[str | None, Query(description="按学生姓名模糊搜索")] = None
    search: Annotated[
        str | None, Query(description="按病例名模糊搜索（只匹配当前可见的名称：进行中的盲盒/隐藏病例用占位文案）")
    ] = None
    case_id: Annotated[int | None, Query(description="按病例ID筛选")] = None
    status: Annotated[str | None, Query(description="按状态筛选(in_progress/completed)")] = None
    review_status: Annotated[str | None, Query(description="按复核状态筛选(pending=已完成未复核/reviewed=已复核)")] = (
        None
    )
    date_from: Annotated[str | None, Query(description="开始日期 ISO 格式 (含)")] = None
    date_to: Annotated[str | None, Query(description="结束日期 ISO 格式 (含)")] = None
    class_id: Annotated[int | None, Query()] = None
    user_id: Annotated[int | None, Query(description="按用户ID筛选（仅 score_review 权限生效）")] = None
    only_student_practice: Annotated[bool, Query(description="只返回学生练习(true)；false=含教师试跑/演示记录")] = True


def _class_student_ids(scope: TenantScope):
    """作用域内任教班的学生 ``user_id`` 子查询（口径同班级成员：``member_role='student'``）。"""
    return select(ClassMembership.user_id).where(
        ClassMembership.class_id.in_(scope.class_ids or {-1}),
        ClassMembership.member_role == MEMBER_ROLE_STUDENT,
    )


def _scoped_records(base, scope: TenantScope):
    """教师侧记录的可见域：院校由记录归属用户的 ``school_id`` 决定，任教班再收窄一次。

    本人记录始终保留：教师试跑/演示记录（``only_student_practice=false``）不在任教班
    学生名单里，若也被收窄掉，教师就无法复盘自己的演示。
    """
    if scope.school_id is not None:
        base = base.join(User, User.id == TrainingRecord.user_id).filter(User.school_id == scope.school_id)
    if scope.class_ids is not None:
        base = base.filter(
            or_(
                TrainingRecord.user_id == scope.user_id,
                TrainingRecord.user_id.in_(_class_student_ids(scope)),
            )
        )
    return base


def _ensure_record_visible(
    db: Session,
    record: TrainingRecord,
    current_user: User,
    scope: TenantScope,
    *,
    denied: str,
) -> None:
    """单条记录的可见域：本人恒可见；他人的记录按院校/任教班收窄，越界一律 404。

    学生自身的路径不经过院校收窄（``user_id`` 就是本人），行为保持不变；
    缺 ``score_review`` 权限看他人记录仍是 403 —— 缺权限不该伪装成"不存在"。
    """
    if record.user_id == current_user.id:
        return
    if not current_user.has_permission("score_review"):
        raise AuthError(detail=denied, status_code=403)
    owner_school = db.query(User.school_id).filter(User.id == record.user_id).scalar()
    require_school(scope, owner_school, what="记录")
    if scope.class_ids is not None and (
        db.query(ClassMembership.id)
        .filter(
            ClassMembership.user_id == record.user_id,
            ClassMembership.member_role == MEMBER_ROLE_STUDENT,
            ClassMembership.class_id.in_(scope.class_ids or {-1}),
        )
        .first()
        is None
    ):
        raise NotFoundError("记录不存在")


def _apply_record_filters(db: Session, base, filters: RecordFilters, current_user: User, scope: TenantScope):
    """把筛选链作用在 *base* 上 —— `/records` 与 `/records/summary` 的唯一实现。"""
    if not current_user.has_permission("score_review"):
        base = base.filter(TrainingRecord.user_id == current_user.id)
    else:
        base = _scoped_records(base, scope)
        if filters.user_id is not None:
            base = base.filter(TrainingRecord.user_id == filters.user_id)
        if filters.student_name:
            base = base.filter(TrainingRecord.user.has(User.display_name.ilike(f"%{filters.student_name}%")))
        if filters.case_id is not None:
            base = base.filter(TrainingRecord.case_id == filters.case_id)
        if filters.class_id is not None:
            # 指定班级必须在本作用域内：跨院校/跨任教班一律 404，不返回空列表冒充"没有数据"
            visible_class(db, scope, filters.class_id)
            base = base.join(ClassMembership, ClassMembership.user_id == TrainingRecord.user_id).filter(
                ClassMembership.class_id == filters.class_id,
                ClassMembership.member_role == "student",
            )
    if filters.search:
        # 只按"界面上可见的名称"匹配，避免盲盒（进行中隐藏病例身份）被搜索框反查出真实标题：
        # 进行中且启用隐藏的记录，其可见名是占位文案；其余记录可见名即 Case.name。
        pattern = f"%{filters.search}%"
        behavior = TrainingRecord.practice_snapshot["behavior"]
        hidden_mode = or_(
            behavior["mode"].astext == TrainingMode.BLIND_BOX.value,
            func.coalesce(behavior["hide_case_info"].astext, "false") == "true",
        )
        hidden_in_progress = and_(
            TrainingRecord.status == TrainingStatus.IN_PROGRESS,
            hidden_mode,
        )
        base = base.join(Case, Case.id == TrainingRecord.case_id).filter(
            or_(
                and_(~hidden_in_progress, Case.name.ilike(pattern)),
                and_(
                    hidden_in_progress,
                    or_(
                        literal(BLIND_BOX_PLACEHOLDER).ilike(pattern),
                        literal(HIDDEN_CASE_PLACEHOLDER).ilike(pattern),
                    ),
                ),
            )
        )

    if filters.only_student_practice:
        base = base.filter(TrainingRecord.is_student_practice == True)

    if filters.status:
        base = base.filter(TrainingRecord.status == filters.status)
    if filters.review_status == "pending":
        # 待复核 = 已完成评分但尚无教师复核（批次 B-3）
        base = (
            base.join(Score, Score.record_id == TrainingRecord.id)
            .outerjoin(ScoreReview, ScoreReview.score_id == Score.id)
            .filter(TrainingRecord.scoring_status == "completed", ScoreReview.id.is_(None))
        )
    elif filters.review_status == "reviewed":
        base = (
            base.join(Score, Score.record_id == TrainingRecord.id)
            .join(ScoreReview, ScoreReview.score_id == Score.id)
            .filter(TrainingRecord.scoring_status == "completed")
        )
    if filters.date_from:
        try:
            df = parse_iso_datetime(filters.date_from)
            base = base.filter(TrainingRecord.start_time >= df)
        except ValueError:
            raise HTTPException(status_code=400, detail=f"无效日期格式: {filters.date_from}")
    if filters.date_to:
        try:
            dt = parse_iso_datetime(filters.date_to)
            base = base.filter(TrainingRecord.start_time <= dt)
        except ValueError:
            raise HTTPException(status_code=400, detail=f"无效日期格式: {filters.date_to}")
    return base


def _summarize_records(db: Session, base) -> TrainingRecordSummary:
    """在 *base*（已筛选的集合）上做聚合。

    聚合单独一条语句：`review_status` 已经 join 过 Score/ScoreReview，这里再 join 一次
    Score 会在 SQL 里出现同名表，所以用 id 子查询圈定同一个集合。
    """
    total = base.order_by(None).count()

    scope_ids = base.order_by(None).with_entities(TrainingRecord.id)
    students, avg_score, avg_duration = (
        db.query(
            func.count(func.distinct(TrainingRecord.user_id)),
            func.avg(grade_expr()),
            # 时长只对**已完成**记录求均值：废弃/失败记录也会写 end_time（finalize），
            # 直接按 end_time 求均值会把半途退出的会话算进"训练时长"。
            func.avg(
                case(
                    (
                        TrainingRecord.status == TrainingStatus.COMPLETED,
                        func.extract("epoch", TrainingRecord.end_time - TrainingRecord.start_time) / 60,
                    ),
                    else_=None,
                )
            ),
        )
        .filter(TrainingRecord.id.in_(scope_ids))
        # INV-3：兜底分不进均值 —— 条件挂在 OUTER JOIN 上，记录本身仍留在集合里
        .outerjoin(Score, and_(Score.record_id == TrainingRecord.id, *grade_conditions()))
        .one()
    )

    return TrainingRecordSummary(
        total=total,
        students=students or 0,
        avg_score=round(float(avg_score), 1) if avg_score is not None else None,
        avg_duration_min=round(float(avg_duration), 1) if avg_duration is not None else None,
    )


@router.get("/records", response_model=PaginatedResponse[TrainingRecordBrief])
def get_records(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    scope: Scope,
    filters: Annotated[RecordFilters, Depends()],
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
    sort_by: Annotated[str, Query(description="排序字段：start_time/score_total/duration")] = "start_time",
    order: Annotated[str, Query(description="排序方向：asc/desc")] = "desc",
):
    base = _apply_record_filters(db, db.query(TrainingRecord), filters, current_user, scope)

    # 查询裁剪：列表只需少量字段。关系列用 load_only，**记录自身**的 4 个宽 JSONB
    # （病例/提示词/评分标准/运行态）在列表里零消费者，逐个 defer —— 它们不是"以后再读"，
    # 而是详情端点的事；列表里仍要 practice_snapshot（盲盒/隐藏病例的占位名读它）。
    query = base.options(
        joinedload(TrainingRecord.case).load_only(Case.id, Case.name),
        joinedload(TrainingRecord.user).load_only(User.id, User.display_name, User.student_id, User.school_id),
        # fallback 也必须在 load_only 里：score_source/score_degraded 都读它，
        # 漏掉就是每行一次延迟查询（列表里 50 次 N+1）
        joinedload(TrainingRecord.score).load_only(Score.id, Score.total_score, Score.reviewed_total, Score.fallback),
        joinedload(TrainingRecord.assignment)
        .load_only(Assignment.id, Assignment.title)
        .joinedload(Assignment.class_)
        .load_only(Class.id, Class.school_id),
        defer(TrainingRecord.case_snapshot),
        defer(TrainingRecord.prompt_snapshot),
        defer(TrainingRecord.rubric_snapshot),
        defer(TrainingRecord.runtime_state),
    )

    # 服务端排序（教师页按分数/时长排序需全局正确，不能只排当前页）
    # 表达式住在 record_sorting：评分列必须用相关子查询，否则会被 joinedload 的
    # 匿名别名 scores_1 打脸（2026-09-26 线上 500）。空值（未评分/未结束）排最后。
    query = query.order_by(*record_sort_expressions(sort_by, order))

    records, total = paginate(query, offset, limit)

    # 复核存在性：单次查询，避免对每行 reviews 集合的 N+1 / joinedload 分页陷阱
    score_ids = [r.score.id for r in records if r.score]
    reviewed_map: set[int] = set()
    if score_ids:
        reviewed_map = {
            row[0] for row in db.query(ScoreReview.score_id).filter(ScoreReview.score_id.in_(score_ids)).all()
        }

    # 院校归属：学生账号的院校优先；平台角色试跑的记录没有院校，回退到作业班级的院校
    school_of = {
        r.id: (r.user.school_id if r.user else None)
        or (r.assignment.class_.school_id if r.assignment and r.assignment.class_ else None)
        for r in records
    }
    school_names = school_name_map(db, school_of.values())

    items = [
        TrainingRecordBrief(
            id=r.id,
            case_id=r.case_id,
            case_name=_hidden_case(r) or (r.case.name if r.case else ""),
            user_id=r.user_id,
            user_display_name=r.user.display_name if r.user else "",
            user_student_id=r.user.student_id if r.user else None,
            school_id=school_of.get(r.id),
            school_name=school_names.get(school_of.get(r.id) or 0),
            score_reviewed=bool(r.score and r.score.id in reviewed_map),
            status=r.status,
            start_time=r.start_time,
            end_time=r.end_time,
            score_total=r.score.effective_total if r.score else None,
            # 成绩来源随列表下发：降级分不得在列表里冒充正常成绩
            score_source=(
                score_source(reviewed_total=r.score.reviewed_total, fallback=r.score.fallback) if r.score else None
            ),
            score_degraded=bool(r.score and r.score.fallback),
            scoring_status=r.scoring_status,
            scoring_error=r.scoring_error,
            is_student_practice=r.is_student_practice,
            assignment_id=r.assignment_id,
            assignment_title=r.assignment.title if r.assignment else None,
        )
        for r in records
    ]
    return PaginatedResponse(items=items, total=total, offset=offset, limit=limit)


@router.get("/records/summary", response_model=TrainingRecordSummary)
def get_records_summary(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    scope: Scope,
    filters: Annotated[RecordFilters, Depends()],
):
    """训练记录的集合统计（列表的聚合视图）。

    与 `/records` 共用同一份筛选（`_apply_record_filters`），所以同一参数下
    `total` 与列表的 `total` 必然相等 —— KPI 数字和它的下钻列表不再是两条代码路径。

    **注册顺序有意放在 `/records/{record_id}` 之前**：否则 "summary" 会被当作
    record_id 去解析（422）。
    """
    base = _apply_record_filters(db, db.query(TrainingRecord), filters, current_user, scope)
    return _summarize_records(db, base)


@router.get("/records/{record_id}/emotion-events")
def get_emotion_events(
    record_id: int,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    scope: Scope,
):
    """情绪事件历史（批次 A-3 轨迹图数据源）：按序返回事件 + 4D 状态快照。

    前端据此绘制 trust/anxiety/irritation/cooperation 轨迹与事件标注。
    """
    record = db.query(TrainingRecord).filter(TrainingRecord.id == record_id).first()
    if not record:
        raise NotFoundError(detail="记录不存在")
    _ensure_record_visible(db, record, current_user, scope, denied="无权查看此记录")

    from models import TrainingSessionEmotionEvent

    rows = (
        db.query(TrainingSessionEmotionEvent)
        .filter(TrainingSessionEmotionEvent.record_id == record_id)
        .order_by(TrainingSessionEmotionEvent.created_at.asc(), TrainingSessionEmotionEvent.id.asc())
        .all()
    )
    events = []
    from modules.training.patient_ai.emotion import EmotionVector
    from modules.training.patient_ai.emotion.renderer import serialize_emotion_vector

    for r in rows:
        after = r.after_state or {}
        # 统一走 serialize_emotion_vector（0-100 四维 + dominant_state）：这是第 4 处序列化点，
        # 此前手写四维导致前端拿不到 dominant_state。缺失快照的旧行保留零值形状。
        after_state = (
            {"trust": 0, "anxiety": 0, "irritation": 0, "cooperation": 0}
            if not after
            else serialize_emotion_vector(EmotionVector.from_dict(after))
        )
        events.append(
            {
                "turn_id": r.turn_id,
                "event_type": r.event_type,
                "confidence": r.confidence,
                "evidence": r.evidence,
                "delta": r.delta or {},
                "after_state": after_state,
            }
        )
    return {"events": events}


@router.get("/records/{record_id}", response_model=TrainingRecordDetail)
def get_record_detail(
    record_id: int,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    scope: Scope,
):
    record = (
        db.query(TrainingRecord)
        .options(
            joinedload(TrainingRecord.case),
            joinedload(TrainingRecord.user),
            joinedload(TrainingRecord.score),
            joinedload(TrainingRecord.messages),
        )
        .filter(TrainingRecord.id == record_id)
        .first()
    )
    if not record:
        raise NotFoundError(detail="记录不存在")

    _ensure_record_visible(db, record, current_user, scope, denied="无权查看此记录")

    case = record.case
    user = record.user
    score = record.score
    score_obj = None
    if score:
        score_obj = ScoreItem.model_validate(score)
        score_meta = score.score_meta or {}
        # 成绩来源与解释：AI 初评、教师复核、系统降级分开可见；
        # 数值分层与能力等第由服务端政策给出（未校准时能力类字段为空）。
        score_obj.effective_total = score.effective_total
        score_obj.source = score_source(reviewed_total=score.reviewed_total, fallback=score.fallback)
        score_obj.grade = grade_view(
            score.effective_total, reviewed_total=score.reviewed_total, fallback=score.fallback
        )
        score_obj.feedback_note = score_meta.get("feedback_note")
        score_obj.incomplete = score_meta.get("incomplete")
        latest_review = (
            db.query(ScoreReview)
            .filter(ScoreReview.score_id == score.id)
            .order_by(ScoreReview.created_at.desc())
            .first()
        )
        if latest_review:
            score_obj.review = ScoreReviewItem(
                detail_scores=latest_review.detail_scores,
                total_score=latest_review.total_score,
                comment=latest_review.comment,
                reviewed_at=latest_review.created_at,
            )
            # 顶层复核信息：让详情响应一次携带全部复核数据，
            # 前端无需再发 GET /review 消除串行瀑布。
            reviewer = (
                db.query(User).filter(User.id == latest_review.reviewed_by).first()
                if latest_review.reviewed_by
                else None
            )
            score_obj.review_status = "reviewed"
            score_obj.reviewed_by_name = reviewer.display_name if reviewer else None
            score_obj.reviewed_at = latest_review.created_at
            score_obj.review_comment = latest_review.comment
    pending_questionnaires = count_pending_required(db, record.user_id, case.id) if case is not None else 0

    case_data = record.case_snapshot or (case.case_data or {} if case else {})
    time_limit = record.time_limit or DEFAULT_TIME_LIMIT_MINUTES
    remaining_seconds = compute_remaining_seconds(record)
    patient_info = _public_patient_info(case_data)
    case_title = case_data.get("title", "") or (case.name if case else "")

    # 继续训练：回填服务器端持久化的情绪(信赖/舒适/状态)与主动追问计数。
    session_state = db.query(TrainingSessionState).filter(TrainingSessionState.record_id == record_id).first()
    emotion = None
    initiative_count = 0
    if session_state is not None:
        # 优先读 4D 新表
        from modules.training.patient_ai.emotion import EmotionRepository

        repo = EmotionRepository()
        es = repo.get(record_id, db)
        if es is not None:
            from modules.training.patient_ai.emotion.renderer import serialize_emotion_vector

            emotion = serialize_emotion_vector(es.vector)
        initiative_count = session_state.initiative_count or 0
    correction_raw = dict(record.runtime_state or {}).get("message_correction")
    correction_state = correction_raw if isinstance(correction_raw, dict) else {}
    mode = normalize_training_mode((record.practice_snapshot or {}).get("behavior", {}).get("mode"))
    correction_limit = int(correction_state.get("limit") or 3)
    correction_used = max(0, int(correction_state.get("used") or 0))
    eligible_last_message_id = None
    if (
        record.status == TrainingStatus.IN_PROGRESS
        and record.scoring_status not in {ScoringStatus.PENDING, ScoringStatus.PROCESSING, ScoringStatus.COMPLETED}
        and score is None
        and correction_used < correction_limit
        and mode != TrainingMode.ASSESSMENT.value
    ):
        ordered_messages = list(record.messages or [])
        patient = ordered_messages[-1] if ordered_messages and ordered_messages[-1].role == "patient" else None
        student_idx = len(ordered_messages) - 2 if patient is not None else len(ordered_messages) - 1
        if student_idx >= 0 and ordered_messages[student_idx].role == "student":
            student = ordered_messages[student_idx]
            mutation = (
                db.query(TrainingAction.id)
                .filter(
                    TrainingAction.record_id == record.id,
                    # 回合本身（kind=chat_turn）不是"工具操作"（在学生发言前登记）
                    TrainingAction.kind != TURN_KIND,
                    TrainingAction.kind != "load",
                    TrainingAction.created_at > student.created_at,
                )
                .first()
            )
            if mutation is None:
                eligible_last_message_id = student.id

    # ── W5 复盘闭环：关键选择投影 + 再练习入口（只对已结束的训练有意义）──
    raw_detail: dict = {}
    rubric_for_review: dict | None = None
    if score is not None:
        rubric_for_review = _resolve_rubric(db, record)
        applicable = (score.score_meta or {}).get("applicable_raw_max")
        if score.raw_detail_scores:
            raw_detail = score.raw_detail_scores
        elif score.detail_scores:
            # 历史记录没有原始层：按展示层反推（分母用当时的 rubric 原始满分），
            # 否则所有本批次之前的记录都会静默失去关键选择投影。
            raw_detail = raw_view_from_display(
                score.detail_scores,
                raw_max=int(applicable or rubric_for_review.get("raw_max", DEFAULT_RAW_MAX)),
                raw_scale=int(rubric_for_review.get("raw_scale", 2)),
            )
    # 系统降级结果不投影"关键选择"：未判定条目不是学生的关键遗漏。
    focus = (
        build_review_focus(raw_detail, rubric_for_review, case_data) if score is not None and not score.fallback else []
    )
    options: dict = {}
    if record.status == TrainingStatus.COMPLETED:
        options = build_practice_options(db, source=record, require_current_revision=require_current_revision)

    hidden_placeholder = _hidden_case(record)
    nursing_sheet, nursing_submitted_at = _load_nursing_record(db, record.id)
    # 本次训练的 workflow 以**记录冻结值**为准（manifest/features/可用性同源）
    workflow = workflow_for_record(record)
    overrides = (record.practice_snapshot or {}).get("features")
    # 本次训练钉住的病例版本（旧记录为 NULL：内容只在 case_snapshot 里）
    case_revision = db.get(CaseRevision, record.case_revision_id) if record.case_revision_id else None
    # 隐藏时全量匿名（姓名/年龄/性别/主诉），避免 PatientInfoTool 等消费点泄露患者特征
    redacted_patient_info = {"name": "患者", "age": 0, "gender": ""}
    return TrainingRecordDetail(
        id=record.id,
        case_id=record.case_id,
        case_name=hidden_placeholder or (case.name if case else ""),
        user_display_name=user.display_name if user else "",
        status=record.status,
        scoring_status=record.scoring_status,
        scoring_error=record.scoring_error,
        start_time=record.start_time,
        end_time=record.end_time,
        time_limit=time_limit,
        remaining_seconds=remaining_seconds,
        mode=mode,
        hide_case_info=bool(hidden_placeholder),
        messages=record.messages,  # ty: ignore[invalid-argument-type]
        clinical_events=_clinical_events(db, record),
        score=score_obj,
        patient_info=PatientPublicInfo.model_validate(redacted_patient_info if hidden_placeholder else patient_info),
        patient_gender="" if hidden_placeholder else normalize_gender(str(patient_info.get("gender") or "")) or "",
        features=workflow.resolve_features(case_data, overrides=overrides),
        manifest=build_session_manifest(
            session_id=record.id,
            status=record.status,
            revision=record.revision,
            case_data=case_data,
            workflow=workflow,
            case_id=record.case_id,
            case_revision_id=record.case_revision_id,
            case_revision_no=case_revision.revision_no if case_revision else None,
            overrides=overrides,
            artifacts=_artifact_states(db, record),
        ),
        patient_name="患者" if hidden_placeholder else patient_info["name"],
        patient_age=0 if hidden_placeholder else patient_info["age"],
        chief_complaint="" if hidden_placeholder else case_data.get("chief_complaint", ""),
        case_title="" if hidden_placeholder else case_title,
        from_assignment=record.assignment_id is not None,
        pending_questionnaires=pending_questionnaires,
        exam_results=dict(record.runtime_state or {}).get("exam_results", []),
        scene=_public_scene(record),
        nursing_record_sheet=nursing_sheet,
        nursing_record_submitted_at=nursing_submitted_at,
        terminal_reason=terminal_reason(record),
        emotion=emotion,
        initiative_count=initiative_count,
        message_correction={
            "used": correction_used,
            "limit": correction_limit,
            "remaining": max(0, correction_limit - correction_used),
            "eligible_last_message_id": eligible_last_message_id,
        },
        # 只有引导模式披露问诊线索；独立考核与盲盒均保持隐藏。
        required_inquiries=(case_data.get("required_inquiries", []) if mode == TrainingMode.GUIDED.value else []),
        # 引导提示优先给"领域 + 评估意义"（蓝图），而不是清单原句。
        guided_hints=(guided_hints(case_data) if mode == TrainingMode.GUIDED.value else []),
        is_student_practice=record.is_student_practice,
        practice=dict((record.practice_snapshot or {}).get("practice") or {}),
        practice_options=options,
        review_focus=focus,
        review_focus_note=review_focus_note(focus),
    )


@router.get("/records/{record_id}/experience")
def export_record_experience(
    record_id: int,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    scope: Scope,
):
    """体验记录导出（JSON 下载）：一次训练的**自包含档案**，供研究者/教师复盘。

    装配逻辑住在 ``modules.training.experience_export``（纯函数、无 IO）——本端点只做
    鉴权与取数。可见性同详情/情绪轨迹：记录本人，或具备 ``score_review`` 权限。
    """
    from models import TrainingSessionEmotionEvent
    from modules.training.experience_export import build_experience_record

    record = (
        db.query(TrainingRecord)
        .options(
            joinedload(TrainingRecord.case),
            joinedload(TrainingRecord.user),
            joinedload(TrainingRecord.score),
            joinedload(TrainingRecord.messages),
        )
        .filter(TrainingRecord.id == record_id)
        .first()
    )
    if not record:
        raise NotFoundError(detail="记录不存在")
    _ensure_record_visible(db, record, current_user, scope, denied="无权导出此记录")

    actions = (
        db.query(TrainingAction)
        .filter(TrainingAction.record_id == record_id)
        .order_by(TrainingAction.created_at.asc(), TrainingAction.id.asc())
        .all()
    )
    emotion_events = (
        db.query(TrainingSessionEmotionEvent)
        .filter(TrainingSessionEmotionEvent.record_id == record_id)
        .order_by(TrainingSessionEmotionEvent.created_at.asc(), TrainingSessionEmotionEvent.id.asc())
        .all()
    )
    case_revision = db.get(CaseRevision, record.case_revision_id) if record.case_revision_id else None
    payload = build_experience_record(
        record,
        list(record.messages or []),
        record.score,
        emotion_events,
        actions,
        # 病例展示名走与详情页同一规则：进行中的盲盒/隐藏病例用占位文案，不因导出而泄露
        case_name=_hidden_case(record) or (record.case.name if record.case else ""),
        case_revision_no=case_revision.revision_no if case_revision else None,
        nursing_record=get_nursing_record(db, record_id),
        rubric=_resolve_rubric(db, record),
    )
    payload["generated_at"] = datetime.now(UTC).isoformat()
    return Response(
        content=json.dumps(payload, ensure_ascii=False, indent=2),
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="experience-record-{record.id}.json"'},
    )
