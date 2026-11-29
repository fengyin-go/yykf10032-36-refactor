"""故障上报领域服务：确认故障后自动生成维修派单。

确认故障可从故障上报工作台发起，也可带着巡检审核回执接续办理；
只确认真实写入且未撤回的草稿，确认有效时按原格式派出维修单。
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

from app.services import action_context
from app.services.base import BaseModuleService

if TYPE_CHECKING:  # pragma: no cover
    from app.services.action_context import ActionContext


class FaultReportService(BaseModuleService):
    MODULE = "fault_report"
    ENTITY = "故障单"
    OPERATION_TERM = "确认故障"
    LIST_FIELDS = ["故障设备", "故障现象", "发现时间", "上报人员", "故障等级", "影响范围", "紧急程度", "备注说明"]
    REQUIRED_FIELDS = ["故障设备", "故障现象", "发现时间"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已修复"]
    ACTION_RULES = {"确认故障": "已确认", "升级等级": "待确认", "标记修复": "已修复"}
    NEGATIVE_ACTIONS = ["升级等级"]

    def run_action_with_context(
        self,
        entry_id: int,
        action: str,
        context: "ActionContext | None",
    ) -> tuple[dict[str, Any] | None, str]:
        entry, message, _ = action_context.dispatch(self, entry_id, action, context)
        return entry, message

    def perform_action(
        self,
        entry_id: int,
        action: str,
        context: "ActionContext | None",
    ) -> tuple[dict[str, Any] | None, str, dict[str, Any] | None]:
        return action_context.dispatch(self, entry_id, action, context)
