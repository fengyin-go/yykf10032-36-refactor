"""仪表抄录领域服务：审核通过且异常标记非空时联动能耗分析报警。"""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

from app.services.base import BaseModuleService
from app.services.data_flow import run_all_flows_for_module

if TYPE_CHECKING:  # pragma: no cover
    from app.services.action_context import ActionContext


class MeterReadingService(BaseModuleService):
    MODULE = "meter_reading"
    ENTITY = "抄表单"
    OPERATION_TERM = "审核抄表"
    LIST_FIELDS = ["仪表编号", "安装位置", "上次读数", "本次读数", "抄录时间", "抄录人员", "异常标记", "备注说明"]
    REQUIRED_FIELDS = ["仪表编号", "安装位置", "上次读数"]
    STATUS_ORDER = ["草稿", "待审核", "已审核", "已存档"]
    ACTION_RULES = {"审核抄表": "已审核", "退回重抄": "草稿", "存档记录": "已存档"}
    NEGATIVE_ACTIONS = ["退回重抄"]

    def run_action_with_context(
        self,
        entry_id: int,
        action: str,
        context: "ActionContext | None",
    ) -> tuple[dict[str, Any] | None, str]:
        entry, message = super().run_action_with_context(entry_id, action, context)
        if entry is not None and action == "审核抄表":
            downstream = run_all_flows_for_module(self.MODULE, entry)
            if downstream:
                message += f"，已联动触发{len(downstream)}条跨模块数据流"
        return entry, message
