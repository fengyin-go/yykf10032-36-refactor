"""维修派单领域服务：完工后自动更新配件数量和关联故障状态。"""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

from app.services.base import BaseModuleService
from app.services.data_flow import run_all_flows_for_module

if TYPE_CHECKING:  # pragma: no cover
    from app.services.action_context import ActionContext


class RepairOrderService(BaseModuleService):
    MODULE = "repair_order"
    ENTITY = "维修单"
    OPERATION_TERM = "接单维修"
    LIST_FIELDS = ["关联故障", "维修班组", "维修人员", "派单时间", "预计完成", "实际完成", "维修费用", "备注说明"]
    REQUIRED_FIELDS = ["关联故障", "维修班组", "维修人员"]
    STATUS_ORDER = ["草稿", "待接单", "维修中", "已完工"]
    ACTION_RULES = {"接单维修": "维修中", "申请配件": "待接单", "完工汇报": "已完工"}
    NEGATIVE_ACTIONS = ["申请配件"]

    def run_action_with_context(
        self,
        entry_id: int,
        action: str,
        context: "ActionContext | None",
    ) -> tuple[dict[str, Any] | None, str]:
        entry, message = super().run_action_with_context(entry_id, action, context)
        if entry is not None and action == "完工汇报":
            downstream = run_all_flows_for_module(self.MODULE, entry)
            if downstream:
                message += f"，已联动触发{len(downstream)}条跨模块数据流"
        return entry, message
