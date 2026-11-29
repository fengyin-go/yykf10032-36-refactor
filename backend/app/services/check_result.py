"""巡检记录领域服务：审核通过后触发跨模块数据流，异常时自动创建故障上报草稿。

审核、撤回审核都走统一的动作来源判断和回执账本，动作归属不再散落在页面里。
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

from app.services import action_context
from app.services.base import BaseModuleService

if TYPE_CHECKING:  # pragma: no cover
    from app.services.action_context import ActionContext


class CheckResultService(BaseModuleService):
    MODULE = "check_result"
    ENTITY = "巡检记录"
    OPERATION_TERM = "撤回审核"
    LIST_FIELDS = ["关联任务", "巡检项目", "检查结果", "异常描述", "检查时间", "检查人员", "现场照片", "备注说明"]
    REQUIRED_FIELDS = ["关联任务", "巡检项目", "检查结果"]
    STATUS_ORDER = ["草稿", "待审核", "审核通过", "已整改"]
    ACTION_RULES = {"审核结果": "审核通过", "撤回审核": "待审核", "退回重检": "草稿", "发起整修": "已整改"}
    NEGATIVE_ACTIONS = ["发起整修"]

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
