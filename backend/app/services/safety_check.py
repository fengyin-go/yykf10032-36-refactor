"""安全检查领域服务：隐患确认后自动创建保养整修任务。"""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

from app.services.base import BaseModuleService
from app.services.data_flow import run_all_flows_for_module

if TYPE_CHECKING:  # pragma: no cover
    from app.services.action_context import ActionContext


class SafetyCheckService(BaseModuleService):
    MODULE = "safety_check"
    ENTITY = "检查单"
    OPERATION_TERM = "确认隐患"
    LIST_FIELDS = ["检查区域", "检查项目", "检查结果", "隐患描述", "检查日期", "检查人员", "整改期限", "备注说明"]
    REQUIRED_FIELDS = ["检查区域", "检查项目", "检查结果"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已消除"]
    ACTION_RULES = {"确认隐患": "已确认", "下达整改": "待确认", "验收整改": "已消除"}
    NEGATIVE_ACTIONS = ["下达整改"]

    def run_action_with_context(
        self,
        entry_id: int,
        action: str,
        context: "ActionContext | None",
    ) -> tuple[dict[str, Any] | None, str]:
        entry, message = super().run_action_with_context(entry_id, action, context)
        if entry is not None and action == "确认隐患":
            downstream = run_all_flows_for_module(self.MODULE, entry)
            if downstream:
                message += f"，已联动触发{len(downstream)}条跨模块数据流"
        return entry, message
