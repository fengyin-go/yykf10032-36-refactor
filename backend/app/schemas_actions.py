"""跨工作台动作回执 API 的请求模型。"""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel


class ReceiptOpenPayload(BaseModel):
    module: str
    action: str
    origin: str | None = None
    source_entry_id: int | None = None
    client_action_id: str | None = None


class ReceiptWithdrawPayload(BaseModel):
    origin: str | None = None
    client_action_id: str | None = None
    receipt: str | None = None


class ActionReceiptOpenResult(BaseModel):
    ok: bool
    message: str
    receipt: dict[str, Any] | None = None


# 兼容旧名字的引用。
ReceiptOpenResult = ActionReceiptOpenResult
