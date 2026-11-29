"""动作办理编排：把来源判断、回执和一次真实落库收拢到同一处。

巡检审核、撤回审核、故障确认三个动作共用这套编排；其他动作原样交给模块
基类处理，输入输出保持不变。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.services import action_source
from app.services.action_source import (
    FAULT_CONFIRM,
    REVIEW,
    REVIEW_WITHDRAW,
    ActionSource,
    client_action_id,
    normalize_action,
    receipt_ref,
    source_for,
    validate_source,
)
from app.services import receipts as receipt_store
from app.services.data_flow import run_all_flows_for_module
from app import store as store_module


def _store():
    # 运行期取当前仓库单例，测试重置或换库后不需要重新导入本模块。
    return store_module.store


REVIEW_STATUSES = ("pending", "committed", "dispatched")
CONFIRMABLE_STATUSES = ("committed",)
WITHDRAWABLE_STATUSES = ("pending", "committed")


@dataclass
class ActionContext:
    """一次动作请求的来源、回执和客户端动作编号。"""

    module: str
    action: str
    origin: str | None = None
    receipt_ref: str | None = None
    client_action_id: str | None = None
    simulate_write_failure: bool = False
    extra: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_payload(cls, module: str, action: str, payload: Any) -> "ActionContext":
        simulate = False
        if isinstance(payload, dict):
            for name in ("simulate_write_failure", "fail_draft_write", "draft_write_failure"):
                if payload.get(name):
                    simulate = True
                    break
        return cls(
            module=module,
            action=normalize_action(action),
            origin=_read(payload, "origin"),
            receipt_ref=receipt_ref(payload),
            client_action_id=client_action_id(payload),
            simulate_write_failure=simulate,
            extra=payload if isinstance(payload, dict) else {},
        )

    @property
    def source(self) -> ActionSource | None:
        return source_for(self.module, self.action)

    def error(self) -> str | None:
        _, error = validate_source(self.module, self.action, self.origin)
        return error


def _read(payload: Any, name: str) -> str | None:
    value = payload.get(name) if isinstance(payload, dict) else getattr(payload, name, None)
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _draft_writer(ctx: ActionContext):
    """测试/演练用：让草稿写入失败，验证切换页面后不会出现可确认草稿。"""
    if not ctx.simulate_write_failure:
        return None

    def writer(rows: list[dict[str, Any]], entry: dict[str, Any]) -> None:
        raise RuntimeError(f"故障草稿 {entry.get('id')} 写入失败")

    return writer


def _find_fault_draft(
    module: str,
    entry_id: int,
    ref: str | None,
) -> dict[str, Any] | None:
    for row in _store().rows("fault_report"):
        if entry_id and int(row.get("source_entry_id", 0) or 0) != entry_id:
            continue
        if ref and row.get("receipt_ref") == ref:
            return row
    return None


def _revert_entry(entry: dict[str, Any], snapshot: dict[str, Any]) -> None:
    entry.clear()
    entry.update(snapshot)


def _base_apply(service: Any, entry_id: int, action: str):
    """调用基类的普通状态流转，不触发任何跨模块编排。"""
    from app.services.base import BaseModuleService

    return BaseModuleService.run_action_with_context(service, entry_id, action, None)


def _flow_message(message: str, downstream: list[dict[str, Any]]) -> str:
    if downstream:
        message += f"，已联动触发{len(downstream)}条跨模块数据流"
    return message


# =============================================================================
# 巡检审核：写草稿前先开回执，响应迟到仍能凭回执接续
# =============================================================================

def perform_review(
    service: Any,
    entry_id: int,
    ctx: ActionContext,
) -> tuple[dict[str, Any] | None, str, dict[str, Any] | None]:
    error = ctx.error()
    if error:
        return None, error, None

    entry = _store().find(service.MODULE, entry_id)
    if entry is None:
        return None, f"{service.ENTITY} {entry_id} 不存在或已归档", None

    receipt = _load_review_receipt(entry_id, ctx)
    if receipt is not None:
        invalid = _review_receipt_error(receipt, entry_id)
        if invalid:
            return None, invalid, receipt
        status = receipt.get("status")
        if status in ("committed", "dispatched"):
            # 迟到的重放或超时重试：直接接回原审核结果，不重复写草稿。
            return entry, f"{service.ENTITY}审核结果已办理，回执 {receipt['ref']} 可继续处置", receipt

    rows = _store().rows("fault_report")
    rows_before = len(rows)

    with receipt_store.ACTION_LOCK:
        # 拿到锁后重新读取，撤回可能已经在等锁期间先生效。
        receipt = _load_review_receipt(entry_id, ctx, create=True)
        if receipt is None:  # pragma: no cover - create=True 时不会为空
            return None, "动作回执创建失败", None
        status = receipt.get("status")
        if status == "withdrawn":
            return None, f"审核回执 {receipt['ref']} 已撤回，不能再写故障草稿", receipt
        if status == "failed":
            return None, f"审核回执 {receipt['ref']} 上次写入失败，没有可确认草稿", receipt
        if status in ("committed", "dispatched"):
            return entry, f"{service.ENTITY}审核结果已办理，回执 {receipt['ref']} 可继续处置", receipt

        snapshot = dict(entry)
        entry_status, message = _base_apply(service, entry_id, ctx.action)
        if entry_status is None:
            receipt_store.update(receipt["ref"], status="failed", message=message,
                                 confirmable=False, withdrawable=False)
            receipt_store.add_event(receipt["ref"], "review_rejected", message=message)
            return None, message, receipt

        try:
            downstream = run_all_flows_for_module(
                service.MODULE,
                entry_status,
                receipt_ref=receipt["ref"],
                draft_writer=_draft_writer(ctx),
            )
        except Exception as exc:  # 草稿写入失败：回滚审核结果，不留下可确认草稿
            _revert_entry(entry, snapshot)
            _truncate_fault_rows(rows, rows_before)
            receipt_store.update(
                receipt["ref"],
                status="failed",
                fault_entry_id=None,
                fault_draft_written=False,
                confirmable=False,
                withdrawable=False,
                message=f"故障草稿写入失败：{exc}",
            )
            receipt_store.add_event(receipt["ref"], "draft_write_failed", error=str(exc))
            return None, f"审核写入失败，未生成可确认草稿：{exc}", receipt

        draft = _find_fault_draft(service.MODULE, entry_id, receipt["ref"])
        message = _flow_message(message, downstream)
        if draft is not None:
            # 回执编号登记到草稿本身，故障上报列表/确认时可直接接续。
            draft["receipt_ref"] = receipt["ref"]
            draft["draft_state"] = "written"
        receipt_store.update(
            receipt["ref"],
            status="committed",
            fault_entry_id=draft.get("id") if draft else None,
            fault_draft_written=draft is not None,
            confirmable=draft is not None,
            withdrawable=True,
            dispatchable=False,
            message=message,
        )
        receipt_store.add_event(
            receipt["ref"], "draft_written" if draft else "review_committed",
            fault_entry_id=draft.get("id") if draft else None,
        )
        return entry, message, receipt


def _load_review_receipt(
    entry_id: int,
    ctx: ActionContext,
    *,
    create: bool = False,
) -> dict[str, Any] | None:
    receipt = receipt_store.receipts.get(receipt_store.valid_ref(ctx.receipt_ref))
    if receipt is not None and receipt.get("kind") != REVIEW:
        return receipt  # 由调用方判定为不匹配
    if receipt is None and ctx.client_action_id:
        receipt = receipt_store.receipts.by_client(ctx.client_action_id)
    if receipt is None and create:
        receipt = receipt_store.receipts.create(
            module="check_result",
            action=ctx.action,
            kind=REVIEW,
            origin=ctx.origin or "check_result",
            source_entry_id=entry_id,
            client_action_id=ctx.client_action_id,
            target_module="fault_report",
            store_token=_store(),
        )
        return receipt
    return receipt


def _review_receipt_error(receipt: dict[str, Any], entry_id: int) -> str | None:
    if receipt.get("kind") != REVIEW:
        return f"回执 {receipt.get('ref')} 不是巡检审核回执"
    if receipt.get("source_entry_id") not in (None, entry_id):
        return (
            f"回执 {receipt.get('ref')} 对应巡检记录 "
            f"{receipt.get('source_entry_id')}，不能办理巡检记录 {entry_id}"
        )
    return None


def _truncate_fault_rows(rows: list[dict[str, Any]], size: int) -> None:
    while len(rows) > size:
        rows.pop()


# =============================================================================
# 撤回审核：撤回先生效则草稿不能确认；已经派单则保留维修处理
# =============================================================================

def perform_withdraw(
    service: Any,
    entry_id: int | None,
    ctx: ActionContext,
) -> tuple[dict[str, Any] | None, str, dict[str, Any] | None]:
    error = ctx.error()
    if error:
        return None, error, None

    target = _locate_review_receipt(entry_id, ctx)
    if target is None:
        return None, "没有可撤回的巡检审核办理回执", None

    with receipt_store.ACTION_LOCK:
        target = receipt_store.receipts.get(target["ref"]) or target

        # 先把巡检审核回执记下来，后面 target 可能切换到撤回回执。
        review_receipt = target
        status = review_receipt.get("status")

        if status in ("withdrawn", "dispatched") and review_receipt.get("withdraw_receipt_ref"):
            # 已经处理过撤回请求，直接按撤回回执返回最终结果，不重复开回执。
            walk = receipt_store.receipts.get(review_receipt["withdraw_receipt_ref"]) or review_receipt
            review_entry = _store().find("check_result", review_receipt.get("source_entry_id"))
            if walk.get("outcome") == "dispatch_retained":
                return None, walk.get("message") or "故障已确认并派出维修单，撤回不生效，后续维修处理保留", walk
            return review_entry, walk.get("message") or "审核已撤回，班组可从原审核办理重检", walk

        if ctx.action == "撤回审核" and status in REVIEW_STATUSES and not review_receipt.get("withdraw_receipt_ref"):
            # 撤回本身也开一张回执：切回原工作台后按它核对最终处理结果。
            withdraw_receipt = receipt_store.receipts.create(
                module=ctx.module,
                action=ctx.action,
                kind=REVIEW_WITHDRAW,
                origin=ctx.origin,
                source_entry_id=review_receipt.get("source_entry_id"),
                client_action_id=ctx.client_action_id,
                target_module="check_result",
                action_stage="withdraw",
                store_token=_store(),
            )
            withdraw_receipt["linked_review_ref"] = review_receipt["ref"]
            review_receipt["withdraw_receipt_ref"] = withdraw_receipt["ref"]
            target = withdraw_receipt

        if status == "failed":
            receipt_store.update(review_receipt["ref"], withdraw_outcome="review_failed")
            receipt_store.add_event(review_receipt["ref"], "withdraw_ignored", reason="review_failed")
            _sync_withdraw_receipt(
                review_receipt, outcome="review_failed",
                message="审核写入失败，没有可撤回的故障草稿")
            return None, "审核写入失败，没有可撤回的故障草稿", target

        if status == "dispatched":
            # 已经实际派单：撤回不再改动故障和维修处理，只记录撤回请求未生效。
            receipt_store.update(review_receipt["ref"], withdraw_outcome="dispatch_retained")
            receipt_store.add_event(review_receipt["ref"], "withdraw_ignored", reason="already_dispatched")
            _sync_withdraw_receipt(
                review_receipt, outcome="dispatch_retained",
                message="故障已确认并派出维修单，撤回不生效，后续维修处理保留")
            return None, "故障已确认并派出维修单，撤回不生效，后续维修处理保留", target

        if status == "pending":
            # 审核请求还在路上：先把回执定为已撤回，迟到的审核写入不再生成草稿。
            receipt_store.update(
                review_receipt["ref"],
                status="withdrawn",
                confirmable=False,
                withdrawable=False,
                dispatchable=False,
                withdraw_outcome="withdrawn_before_write",
                message="审核尚未写入草稿，撤回先生效",
            )
            receipt_store.add_event(review_receipt["ref"], "withdrawn_before_write")
            _sync_withdraw_receipt(review_receipt, outcome="withdrawn_before_write")
            review_entry = _store().find("check_result", review_receipt.get("source_entry_id"))
            return review_entry, "审核已撤回，未生成可确认的故障草稿", target

        # status == committed：草稿已真实写入，撤回并退回原审核重检。
        draft_id = review_receipt.get("fault_entry_id")
        draft = _store().find("fault_report", int(draft_id)) if draft_id else None
        if draft is None:
            draft = _find_fault_draft(
                "check_result", review_receipt.get("source_entry_id"), review_receipt["ref"])
        if draft is not None and not draft.get("withdrawn") and draft.get("status") != "已撤回":
            draft["status"] = "已撤回"
            draft["pending"] = False
            draft["abnormal"] = False
            draft["withdrawn"] = True
            draft["draft_state"] = "withdrawn"
            draft["备注说明"] = (
                f"{draft.get('备注说明', '')}；审核回执 {review_receipt['ref']} 已撤回".strip("；"))

        receipt_store.update(
            review_receipt["ref"],
            status="withdrawn",
            confirmable=False,
            withdrawable=False,
            dispatchable=False,
            withdraw_outcome="withdrawn",
            message="审核结果已撤回，班组可从原审核办理重检",
        )
        receipt_store.add_event(
            review_receipt["ref"], "withdrawn", fault_entry_id=draft.get("id") if draft else None)
        _sync_withdraw_receipt(
            review_receipt, outcome="withdrawn", message="审核结果已撤回，班组可从原审核办理重检")

        review_entry = _store().find("check_result", review_receipt.get("source_entry_id"))
        if review_entry is not None and review_entry.get("status") == "审核通过":
            review_entry["status"] = "待审核"
            review_entry["pending"] = True
        return review_entry, "审核结果已撤回，班组可从原审核办理重检", target


def _sync_withdraw_receipt(
    review_receipt: dict[str, Any],
    *,
    outcome: str,
    message: str | None = None,
) -> None:
    """把撤回处理结果同步到撤回回执，供原工作台核对。"""
    withdraw_ref = review_receipt.get("withdraw_receipt_ref")
    if not withdraw_ref:
        return
    effective = outcome in ("withdrawn", "withdrawn_before_write")
    receipt_store.update(
        withdraw_ref,
        status="withdrawn" if effective else "dispatched",
        outcome=outcome,
        effective=effective,
        confirmable=False,
        withdrawable=False,
        fault_entry_id=review_receipt.get("fault_entry_id"),
        repair_entry_id=review_receipt.get("repair_entry_id"),
        # 已经派单时撤回未生效，保留实际派出的维修处理。
        retained_repair_entry_id=review_receipt.get("repair_entry_id") if not effective else None,
        message=message or review_receipt.get("message", ""),
    )
    receipt_store.add_event(withdraw_ref, "withdraw_result", outcome=outcome, effective=effective)


def _locate_review_receipt(entry_id: int | None, ctx: ActionContext) -> dict[str, Any] | None:
    candidate = receipt_store.receipts.get(receipt_store.valid_ref(ctx.receipt_ref))
    if candidate is not None:
        if candidate.get("kind") == REVIEW:
            return candidate
        if candidate.get("kind") == REVIEW_WITHDRAW and candidate.get("linked_review_ref"):
            return receipt_store.receipts.get(candidate["linked_review_ref"])
    if ctx.client_action_id:
        candidate = receipt_store.receipts.by_client(ctx.client_action_id)
        if candidate is not None and candidate.get("kind") == REVIEW:
            return candidate
    if entry_id is not None:
        latest = receipt_store.receipts.latest_for_source(
            "check_result", entry_id, kind=REVIEW, statuses=REVIEW_STATUSES
        )
        if latest is not None:
            return latest
        # 只回退到已结束（如已撤回）的回执，避免撤回后再按巡检记录编号重新审核时
        # 被旧回执拦住。
        closed = receipt_store.receipts.latest_for_source(
            "check_result", entry_id, kind=REVIEW, statuses=("withdrawn", "dispatched", "failed")
        )
        if closed is not None:
            return closed
        draft = _find_fault_draft("check_result", entry_id, None)
        if draft is not None and draft.get("receipt_ref"):
            return receipt_store.receipts.get(receipt_store.valid_ref(draft["receipt_ref"]))
    return None


# =============================================================================
# 故障确认：只认真实写入且未撤回的草稿，确认有效时按原格式派单
# =============================================================================

def perform_fault_confirm(
    service: Any,
    entry_id: int,
    ctx: ActionContext,
) -> tuple[dict[str, Any] | None, str, dict[str, Any] | None]:
    error = ctx.error()
    if error:
        return None, error, None

    entry = _store().find(service.MODULE, entry_id)
    if entry is None:
        return None, f"{service.ENTITY} {entry_id} 不存在或已归档", None

    receipt = _load_fault_receipt(entry_id, ctx)
    invalid = _fault_receipt_error(receipt, entry_id)
    if invalid:
        return None, invalid, receipt
    if receipt is not None and receipt.get("status") == "dispatched":
        return entry, f"故障已确认，维修单 {receipt.get('repair_entry_id')} 已按回执派出", receipt

    with receipt_store.ACTION_LOCK:
        receipt = receipt_store.receipts.get(receipt["ref"]) if receipt else _load_fault_receipt(entry_id, ctx)
        invalid = _fault_receipt_error(receipt, entry_id)
        if invalid:
            return None, invalid, receipt

        if receipt is None and entry.get("status") == "已确认":
            # 没有回执且已经确认过（直接确认或确认后再次点击），幂等返回，不重复派单。
            return entry, "故障已确认，维修单已派出，已联动触发1条跨模块数据流", None

        if entry.get("withdrawn") or entry.get("status") == "已撤回":
            return None, "该故障草稿已撤回，不能确认", receipt
        if receipt is not None:
            if receipt.get("status") == "withdrawn":
                return None, "该故障草稿的审核已撤回，不能确认", receipt
            if receipt.get("status") == "dispatched":
                return entry, f"故障已确认，维修单 {receipt.get('repair_entry_id')} 已按回执派出", receipt
            if receipt.get("status") == "failed":
                return None, "审核写入失败，没有可确认的故障草稿", receipt
            if receipt.get("status") == "pending":
                return None, "审核尚未写入故障草稿，不能确认", receipt
            if not receipt.get("fault_draft_written"):
                return None, "回执没有关联真实写入的故障草稿，不能确认", receipt

        entry_status, message = _base_apply(service, entry_id, ctx.action)
        if entry_status is None:
            return None, message, receipt

        downstream = run_all_flows_for_module(service.MODULE, entry_status)
        message = _flow_message(message, downstream)
        repair = next((row for row in downstream if "关联故障" in row), None)
        if receipt is not None:
            receipt_store.update(
                receipt["ref"],
                status="dispatched",
                confirmable=False,
                withdrawable=False,
                dispatchable=False,
                repair_entry_id=repair.get("id") if repair else None,
                message=message,
            )
            receipt_store.add_event(
                receipt["ref"], "fault_confirmed",
                repair_entry_id=repair.get("id") if repair else None,
            )
        return entry, message, receipt


def _load_fault_receipt(entry_id: int, ctx: ActionContext) -> dict[str, Any] | None:
    if ctx.receipt_ref:
        return receipt_store.receipts.get(receipt_store.valid_ref(ctx.receipt_ref))
    if ctx.client_action_id:
        found = receipt_store.receipts.by_client(ctx.client_action_id)
        if found is not None:
            return found
    # 没有显式回执时，只接续这份草稿自己登记的来源回执，避免认错草稿。
    entry = _store().find("fault_report", entry_id)
    if entry is not None and entry.get("receipt_ref"):
        return receipt_store.receipts.get(receipt_store.valid_ref(entry["receipt_ref"]))
    return None


def _fault_receipt_error(receipt: dict[str, Any] | None, entry_id: int) -> str | None:
    if receipt is None:
        return None
    if receipt.get("kind") != REVIEW:
        return f"回执 {receipt.get('ref')} 不是巡检审核回执"
    fault_id = receipt.get("fault_entry_id")
    if fault_id is not None and int(fault_id) != entry_id:
        return f"回执 {receipt.get('ref')} 关联故障草稿 {fault_id}，不能确认故障单 {entry_id}"
    return None


# =============================================================================
# 统一入口
# =============================================================================

def dispatch(
    service: Any,
    entry_id: int | None,
    action: str,
    ctx: ActionContext | None,
) -> tuple[dict[str, Any] | None, str, dict[str, Any] | None]:
    normalized = normalize_action(action)
    context = ctx or ActionContext(module=service.MODULE, action=normalized)
    context.action = normalized

    kind = action_source.action_kind(service.MODULE, normalized)
    if kind == REVIEW and entry_id is not None:
        return perform_review(service, entry_id, context)
    if kind == REVIEW_WITHDRAW:
        return perform_withdraw(service, entry_id, context)
    if kind == FAULT_CONFIRM and entry_id is not None:
        return perform_fault_confirm(service, entry_id, context)

    source, error = validate_source(service.MODULE, normalized, context.origin)
    if error:
        return None, error, None
    entry, message = _base_apply(service, entry_id, normalized)  # type: ignore[arg-type]
    return entry, message, None
