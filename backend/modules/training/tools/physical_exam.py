"""查体命令只记录病例声明的结果；事务和请求幂等由 tools.service 持有。"""

from core.exceptions import ValidationError
from modules.training.tools.physical_exam_rules import handle_operation

from .base import ToolContext, ToolHandler, ToolResult, copy_runtime_state


class PhysicalExamHandler(ToolHandler):
    tool_name = "physical_exam"
    actions = frozenset({"measure"})

    async def handle(self, action: str, params: dict, ctx: ToolContext) -> ToolResult:
        op_type = params.get("op_type", "")
        if not op_type:
            raise ValidationError(detail="缺少 op_type")
        result = handle_operation(op_type, ctx.case_data)
        state = copy_runtime_state(ctx)
        previous = state.get("exam_results")
        results = list(previous) if isinstance(previous, list) else []
        results.append(dict(result))
        state["exam_results"] = results
        ctx.record.runtime_state = state
        return ToolResult(ok=True, data={"op_type": op_type, "result": result, "all_results": results})
