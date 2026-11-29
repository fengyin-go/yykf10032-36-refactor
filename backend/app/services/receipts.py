"""动作回执账本：记录跨工作台动作的办理意图、真实写入结果和最终归属。

回执是“切页后继续办理”的唯一凭据：巡检审核在服务端写草稿前先开回执，
响应超时后原经手人切到故障上报，仍可按回执找回刚写入的真实草稿；
故障主管也可以凭同一份回执提交确认。确认和撤回谁先落库由动作锁裁决，
同一份草稿不会同时处于“可派单”和“已撤回”。
"""
from __future__ import annotations

import threading
from datetime import datetime
from typing import Any

# 回执状态
PENDING = "pending"          # 已受理，尚未落库
COMMITTED = "committed"      # 审核已落库，故障草稿已真实写入
DISPATCHED = "dispatched"    # 故障已确认，维修单已实际派出
WITHDRAWN = "withdrawn"      # 撤回先生效，草稿不可再确认
FAILED = "failed"            # 审核写入失败，没有可确认的草稿

# 所有跨工作台动作共用一把锁：确认和撤回的“先到先得”在这里保证原子性。
ACTION_LOCK = threading.RLock()


class ReceiptLedger:
    def __init__(self) -> None:
        self._items: dict[str, dict[str, Any]] = {}
        self._sequence = 0

    def reset(self) -> None:
        with ACTION_LOCK:
            self._items.clear()
            self._sequence = 0

    def _next_ref(self) -> str:
        self._sequence += 1
        return f"RCPT-{self._sequence:04d}"

    def create(
        self,
        *,
        module: str,
        action: str,
        kind: str,
        origin: str | None,
        source_entry_id: int | None,
        client_action_id: str | None,
        target_module: str | None,
        status: str = PENDING,
        message: str = "",
        action_stage: str | None = None,
        store_token: Any = None,
    ) -> dict[str, Any]:
        with ACTION_LOCK:
            # 同一个客户端动作编号只开一张回执：超时重试、迟到重放都回到原回执。
            if client_action_id:
                existed = self.by_client(client_action_id)
                if existed is not None:
                    return existed
            now = datetime.now().isoformat(timespec="seconds")
            receipt: dict[str, Any] = {
                "ref": self._next_ref(),
                "client_action_id": client_action_id,
                "module": module,
                "action": action,
                "kind": kind,
                "action_stage": action_stage,
                "store_token": store_token,
                "origin": origin,
                "target_module": target_module,
                "source_entry_id": source_entry_id,
                "status": status,
                "fault_entry_id": None,
                "fault_draft_written": False,
                "repair_entry_id": None,
                "confirmable": False,
                "withdrawable": False,
                "dispatchable": False,
                "withdraw_outcome": None,
                "downstream_effects": [],
                "message": message,
                "created_at": now,
                "updated_at": now,
                "events": [
                    {"at": now, "event": "opened", "status": status},
                ],
            }
            self._items[receipt["ref"]] = receipt
            return receipt

    def get(self, ref: str | None) -> dict[str, Any] | None:
        if not ref:
            return None
        return self._items.get(str(ref))

    def is_current(self, ref: str | None) -> bool:
        """回执是否仍对应当前数据仓库；仓库重置后旧回执自动失效。"""
        from app import store as store_module

        item = self.get(ref)
        if item is None:
            return False
        token = item.get("store_token")
        return token is None or token is store_module.store

    def by_client(self, client_action_id: str | None) -> dict[str, Any] | None:
        if not client_action_id:
            return None
        latest = None
        for item in self._items.values():
            if item.get("client_action_id") == client_action_id and self.is_current(item["ref"]):
                latest = item
        return latest

    def all(self) -> list[dict[str, Any]]:
        return [item for item in self._items.values() if self.is_current(item["ref"])]

    def for_source(
        self,
        module: str,
        entry_id: int | None,
        *,
        kind: str | None = None,
        statuses: tuple[str, ...] | None = None,
    ) -> list[dict[str, Any]]:
        items = [
            item for item in self._items.values()
            if item.get("module") == module
            and self.is_current(item["ref"])
            and (entry_id is None or item.get("source_entry_id") == entry_id)
            and (kind is None or item.get("kind") == kind)
            and (statuses is None or item.get("status") in statuses)
        ]
        return items

    def latest_for_source(
        self,
        module: str,
        entry_id: int | None,
        *,
        kind: str | None = None,
        statuses: tuple[str, ...] | None = None,
    ) -> dict[str, Any] | None:
        items = self.for_source(module, entry_id, kind=kind, statuses=statuses)
        return items[-1] if items else None

    def update(self, ref: str, **fields: Any) -> dict[str, Any] | None:
        with ACTION_LOCK:
            item = self._items.get(ref)
            if item is None:
                return None
            item.update(fields)
            item["updated_at"] = datetime.now().isoformat(timespec="seconds")
            return item

    def discard(self, ref: str | None) -> None:
        """丢弃失效回执：数据仓库被重置后，旧回执不能再指向新数据。"""
        if not ref:
            return
        with ACTION_LOCK:
            self._items.pop(str(ref), None)

    def add_event(self, ref: str, event: str, **extra: Any) -> dict[str, Any] | None:
        with ACTION_LOCK:
            item = self._items.get(ref)
            if item is None:
                return None
            now = datetime.now().isoformat(timespec="seconds")
            item.setdefault("events", []).append({"at": now, "event": event, **extra})
            item["updated_at"] = now
            return item


receipts = ReceiptLedger()


def update(ref: str, **fields: Any) -> dict[str, Any] | None:
    return receipts.update(ref, **fields)


def add_event(ref: str, event: str, **extra: Any) -> dict[str, Any] | None:
    return receipts.add_event(ref, event, **extra)


def valid_ref(value: Any) -> str | None:
    """回执编号必须指向当前账本里仍有效的回执，失效编号按未提供处理。"""
    text = str(value).strip() if value is not None else ""
    if not text:
        return None
    return text if receipts.is_current(text) else None


def public_receipt(receipt: dict[str, Any]) -> dict[str, Any]:
    """给接口返回的回执副本，避免调用方直接改到账本。"""
    return {
        "ref": receipt.get("ref"),
        "client_action_id": receipt.get("client_action_id"),
        "module": receipt.get("module"),
        "action": receipt.get("action"),
        "kind": receipt.get("kind"),
        "action_stage": receipt.get("action_stage"),
        "origin": receipt.get("origin"),
        "target_module": receipt.get("target_module"),
        "source_entry_id": receipt.get("source_entry_id"),
        "status": receipt.get("status"),
        "fault_entry_id": receipt.get("fault_entry_id"),
        "fault_draft_written": receipt.get("fault_draft_written"),
        "repair_entry_id": receipt.get("repair_entry_id"),
        "confirmable": receipt.get("confirmable"),
        "withdrawable": receipt.get("withdrawable"),
        "dispatchable": receipt.get("dispatchable"),
        "withdraw_outcome": receipt.get("withdraw_outcome"),
        "outcome": receipt.get("outcome"),
        "effective": receipt.get("effective"),
        "linked_review_ref": receipt.get("linked_review_ref"),
        "retained_repair_entry_id": receipt.get("retained_repair_entry_id"),
        "message": receipt.get("message"),
        "created_at": receipt.get("created_at"),
        "updated_at": receipt.get("updated_at"),
        "events": list(receipt.get("events", [])),
    }
