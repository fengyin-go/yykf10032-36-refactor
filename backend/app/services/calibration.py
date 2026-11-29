"""设备校准领域服务：校准过期时自动更新保养记录保养状态。"""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

from app.services.base import BaseModuleService
from app.services.data_flow import run_all_flows_for_module

if TYPE_CHECKING:  # pragma: no cover
    from app.services.action_context import ActionContext


class CalibrationService(BaseModuleService):
    MODULE = "calibration"
    ENTITY = "校准单"
    OPERATION_TERM = "确认校准"
    LIST_FIELDS = ["设备编号", "校准项目", "标准值", "实测值", "校准日期", "校准人员", "有效期至", "备注说明"]
    REQUIRED_FIELDS = ["设备编号", "校准项目", "标准值"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已过期"]
    ACTION_RULES = {"确认校准": "已确认", "安排复校": "待确认", "标记过期": "已过期"}
    NEGATIVE_ACTIONS = ["标记过期", "安排复校"]

    def run_action_with_context(
        self,
        entry_id: int,
        action: str,
        context: "ActionContext | None",
    ) -> tuple[dict[str, Any] | None, str]:
        entry, message = super().run_action_with_context(entry_id, action, context)
        if entry is not None and action == "标记过期":
            downstream = run_all_flows_for_module(self.MODULE, entry)
            if downstream:
                message += f"，已联动触发{len(downstream)}条跨模块数据流"
        return entry, message
