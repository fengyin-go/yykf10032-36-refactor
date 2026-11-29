"""动作来源判断：巡检审核 → 故障继续处置共用的动作归属与来源校验。

页面上的动作归属、回执接续都从这里取，避免巡检记录和故障上报各自写一套
“这个动作是谁发起的、能不能带着回执继续办理”的判断。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ActionSource:
    """一个业务动作的来源描述。"""

    module: str
    action: str
    kind: str
    target_module: str | None = None
    allowed_origins: tuple[str, ...] = ()
    accepts_receipt: bool = False
    produces_receipt: bool = False


REVIEW = "review"
REVIEW_WITHDRAW = "review_withdraw"
FAULT_CONFIRM = "fault_confirm"
GENERIC = "generic"

# 动作别名：页面按钮、接口调用和旧脚本可能用不同写法，统一到领域动作名。
ACTION_ALIASES: dict[str, str] = {
    "撤回": "撤回审核",
    "撤回审核结果": "撤回审核",
    "撤销审核": "撤回审核",
    "撤销审核结果": "撤回审核",
    "撤回巡检审核": "撤回审核",
    "撤回回执": "撤回审核",
    "withdraw": "撤回审核",
    "cancel_review": "撤回审核",
    "审核": "审核结果",
    "审核通过": "审核结果",
    "review": "审核结果",
    "确认": "确认故障",
    "confirm_fault": "确认故障",
}

# 只有这里登记的动作才有跨工作台的来源含义；其余动作仍是普通模块动作。
ACTION_SOURCES: dict[tuple[str, str], ActionSource] = {
    ("check_result", "审核结果"): ActionSource(
        module="check_result",
        action="审核结果",
        kind=REVIEW,
        target_module="fault_report",
        allowed_origins=("check_result",),
        produces_receipt=True,
    ),
    ("check_result", "撤回审核"): ActionSource(
        module="check_result",
        action="撤回审核",
        kind=REVIEW_WITHDRAW,
        target_module="fault_report",
        # 原经手人可以在巡检记录里撤回，也可以在故障上报页面接续回执后撤回。
        allowed_origins=("check_result", "fault_report"),
        accepts_receipt=True,
        produces_receipt=True,
    ),
    ("fault_report", "确认故障"): ActionSource(
        module="fault_report",
        action="确认故障",
        kind=FAULT_CONFIRM,
        target_module="repair_order",
        # 故障主管从故障上报发起，或从巡检审核回执接续办理。
        allowed_origins=("fault_report", "check_result"),
        accepts_receipt=True,
    ),
}


def normalize_action(action: str) -> str:
    action = (action or "").strip()
    return ACTION_ALIASES.get(action, action)


def source_for(module: str, action: str) -> ActionSource | None:
    return ACTION_SOURCES.get((module, normalize_action(action)))


def action_kind(module: str, action: str) -> str:
    source = source_for(module, action)
    return source.kind if source else GENERIC


def is_review_action(module: str, action: str) -> bool:
    return action_kind(module, action) == REVIEW


def is_withdraw_action(module: str, action: str) -> bool:
    return action_kind(module, action) == REVIEW_WITHDRAW


def is_fault_confirm_action(module: str, action: str) -> bool:
    return action_kind(module, action) == FAULT_CONFIRM


def validate_source(
    module: str,
    action: str,
    origin: str | None,
) -> tuple[ActionSource | None, str | None]:
    """校验动作是否属于该模块，以及来源工作台是否允许发起它。

    返回 ``(动作来源, 错误说明)``；错误说明非空时不应继续执行动作。
    """
    normalized = normalize_action(action)
    source = ACTION_SOURCES.get((module, normalized))
    if source is None:
        # 普通动作不参与跨工作台来源判断，保持原来的输入输出。
        return None, None
    if origin and origin not in source.allowed_origins:
        allowed = "、".join(source.allowed_origins)
        return source, f"动作「{normalized}」不能从{origin}发起，应由{allowed}工作台办理"
    return source, None


def receipt_ref(payload: Any) -> str | None:
    """从请求负载里取动作回执；兼容几种常见字段名。"""
    if payload is None:
        return None
    for name in ("receipt", "action_receipt", "receipt_id", "回执"):
        value = (
            payload.get(name)
            if isinstance(payload, dict)
            else getattr(payload, name, None)
        )
        if value:
            text = str(value).strip()
            if text:
                return text
    return None


def client_action_id(payload: Any) -> str | None:
    """客户端在发请求前就生成的动作编号，用于响应迟到/超时后仍能找回回执。"""
    if payload is None:
        return None
    for name in ("client_action_id", "request_id", "action_id"):
        value = (
            payload.get(name)
            if isinstance(payload, dict)
            else getattr(payload, name, None)
        )
        if value:
            text = str(value).strip()
            if text:
                return text
    return None
