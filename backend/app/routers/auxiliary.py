"""固定路径的辅助接口：动作回执、跨模块数据流。

这些路径必须比 ``/api/{module}`` 先注册，否则会被动态模块路由吞掉。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query

from app.schemas import ActionResult
from app.schemas_actions import (
    ActionReceiptOpenResult,
    ReceiptOpenPayload,
    ReceiptWithdrawPayload,
)
from app.services import service_for
from app.services.action_context import ActionContext
from app.services.data_flow import DATA_FLOWS
from app.services.receipts import public_receipt, receipts, valid_ref
from app.store import store

router = APIRouter(prefix="/api", tags=["业务资源"])


# ======== 动作回执接口 ========

@router.get("/action-receipts", response_model=list[dict])
def list_action_receipts(module: str | None = Query(default=None)) -> list[dict[str, Any]]:
    """列出动作回执；可按来源模块过滤。"""
    return [
        public_receipt(item)
        for item in receipts.all()
        if module is None or item.get("module") == module or item.get("target_module") == module
    ]


@router.post("/action-receipts/open", response_model=ActionReceiptOpenResult)
def open_action_receipt(payload: ReceiptOpenPayload) -> ActionReceiptOpenResult:
    """切页后先按客户端动作编号/回执编号查回执，查不到才新开。

    这样巡检审核响应超时后，切到故障上报仍能接续同一份回执；
    迟到重放的请求也会回到现有回执，不再新写一份草稿。
    """
    from app.services import action_source

    normalized = action_source.normalize_action(payload.action)
    source, error = action_source.validate_source(payload.module, normalized, payload.origin)
    if error:
        return ActionReceiptOpenResult(ok=False, message=error)
    if source is None:
        return ActionReceiptOpenResult(ok=False, message=f"动作「{normalized}」不是跨工作台动作")

    existing = receipts.by_client(payload.client_action_id)
    if existing is not None:
        return ActionReceiptOpenResult(
            ok=True, message=f"接续动作回执 {existing['ref']}", receipt=public_receipt(existing))

    if source.kind == "fault_confirm":
        # 确认故障本身不另开回执：它接续这份草稿对应的巡检审核回执。
        linked = _review_receipt_for_fault(payload.source_entry_id)
        if linked is None:
            return ActionReceiptOpenResult(
                ok=False, message="没有找到可接续的巡检审核回执，草稿可能尚未真实写入")
        return ActionReceiptOpenResult(
            ok=True, message=f"接续巡检审核回执 {linked['ref']}", receipt=public_receipt(linked))

    closed = receipts.latest_for_source(
        payload.module, payload.source_entry_id, kind=source.kind,
        statuses=("withdrawn", "dispatched", "failed"))
    if closed is not None and closed.get("status") != "withdrawn":
        return ActionReceiptOpenResult(
            ok=True, message=f"动作已办理，回执 {closed['ref']} 已结束", receipt=public_receipt(closed))

    receipt = receipts.create(
        module=payload.module,
        action=normalized,
        kind=source.kind,
        origin=payload.origin or payload.module,
        source_entry_id=payload.source_entry_id,
        client_action_id=payload.client_action_id,
        target_module=source.target_module,
        store_token=store,
    )
    return ActionReceiptOpenResult(
        ok=True, message=f"已受理，回执 {receipt['ref']}", receipt=public_receipt(receipt))


def _review_receipt_for_fault(fault_entry_id: int | None) -> dict[str, Any] | None:
    if fault_entry_id is None:
        return None
    draft = store.find("fault_report", int(fault_entry_id))
    if draft is None or not draft.get("receipt_ref"):
        return None
    item = receipts.get(valid_ref(draft["receipt_ref"]))
    if item is None or item.get("kind") != "review":
        return None
    return item


@router.post("/action-receipts/{ref}/withdraw", response_model=ActionResult)
def withdraw_by_receipt(ref: str, payload: ReceiptWithdrawPayload) -> ActionResult:
    """原经手人切页后按回执撤回巡检审核。"""
    item = receipts.get(valid_ref(ref))
    if item is None:
        return ActionResult(ok=False, message=f"动作回执 {ref} 不存在")
    origin = payload.origin or "fault_report"
    service = service_for("check_result")
    if service is None:  # pragma: no cover
        raise HTTPException(status_code=404, detail="巡检记录服务未注册")
    context = ActionContext(
        module="check_result",
        action="撤回审核",
        origin=origin,
        receipt_ref=ref,
        client_action_id=payload.client_action_id,
    )
    entry, message, receipt = service.perform_action(
        item.get("source_entry_id") or 0, "撤回审核", context)
    return ActionResult(
        ok=entry is not None,
        message=message,
        entry=entry,
        receipt=public_receipt(receipt) if receipt is not None else None,
    )


@router.get("/action-receipts/{ref}", response_model=dict)
def get_action_receipt(ref: str) -> dict[str, Any]:
    """按回执编号读取办理进度，切页后用来恢复待处理动作。"""
    item = receipts.get(valid_ref(ref))
    if item is None:
        raise HTTPException(status_code=404, detail=f"动作回执 {ref} 不存在")
    return public_receipt(item)


# ======== 跨模块数据流接口 ========

@router.get("/data-flows", response_model=list[dict])
def list_data_flows() -> list[dict[str, Any]]:
    """列出所有跨模块数据流定义。"""
    return [
        {"key": key, "name": flow["name"], "desc": flow["desc"],
         "source": flow["source"], "target": flow["target"]}
        for key, flow in DATA_FLOWS.items()
    ]


@router.get("/data-flows/{flow_key}", response_model=dict)
def get_data_flow(flow_key: str) -> dict[str, Any]:
    """查看单条数据流的详情。"""
    flow = DATA_FLOWS.get(flow_key)
    if flow is None:
        raise HTTPException(status_code=404, detail=f"数据流 {flow_key} 不存在")
    return {"key": flow_key, "name": flow["name"], "desc": flow["desc"],
            "source": flow["source"], "target": flow["target"]}


@router.post("/data-flows/{flow_key}/dry-run", response_model=ActionResult)
def dry_run_data_flow(flow_key: str, payload: dict[str, Any]) -> ActionResult:
    """对指定数据流执行干跑（不修改 store，仅返回理论结果描述）。"""
    flow = DATA_FLOWS.get(flow_key)
    if flow is None:
        return ActionResult(ok=False, message=f"数据流 {flow_key} 不存在")
    return ActionResult(
        ok=True,
        message=f"数据流「{flow['name']}」干跑完成：{flow['desc']}",
        entry={"source_module": flow["source"], "target_module": flow["target"],
               "input_entity_id": payload.get("entry_id")})
