"""跨工作台动作归属与回执测试。

覆盖：
- 巡检审核 → 故障继续处置的共用来源判断
- 审核响应超时后切页接续回执
- 撤回与确认的先后裁决
- 审核写入失败不会留下可确认草稿
"""
from __future__ import annotations

import copy
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import store as store_module
from app.seed import SEED_ROWS as _ORIGINAL_SEED


def _store():
    # 其他测试会 reload app.store，这里每次取当前单例，避免测到旧仓库。
    return store_module.store


def _reset():
    current = _store()
    current._tables = {name: [dict(row) for row in rows] for name, rows in _ORIGINAL_SEED.items()}
    from app.services.receipts import receipts
    receipts.reset()


@pytest.fixture(autouse=True)
def clean_state():
    _reset()
    yield
    _reset()


def _review(entry_id: int, client_action_id: str, origin: str = "check_result"):
    from app.services import service_for
    from app.services.action_context import ActionContext

    service = service_for("check_result")
    return service.perform_action(
        entry_id,
        "审核结果",
        ActionContext(module="check_result", action="审核结果",
                      origin=origin, client_action_id=client_action_id),
    )


def _confirm(entry_id: int, receipt_ref: str | None = None, client_action_id: str = "confirm"):
    from app.services import service_for
    from app.services.action_context import ActionContext

    service = service_for("fault_report")
    return service.perform_action(
        entry_id,
        "确认故障",
        ActionContext(module="fault_report", action="确认故障",
                      origin="fault_report", receipt_ref=receipt_ref,
                      client_action_id=client_action_id),
    )


def _withdraw(entry_id: int | None, receipt_ref: str, origin: str = "fault_report"):
    from app.services import service_for
    from app.services.action_context import ActionContext

    service = service_for("check_result")
    return service.perform_action(
        entry_id,
        "撤回审核",
        ActionContext(module="check_result", action="撤回审核",
                      origin=origin, receipt_ref=receipt_ref),
    )


def _drafts_for(entry_id: int):
    return [row for row in _store().rows("fault_report") if row.get("source_entry_id") == entry_id]


class TestSharedActionSource:
    def test_review_is_owned_by_check_result(self):
        from app.services.action_source import validate_source

        source, error = validate_source("check_result", "审核结果", "check_result")
        assert error is None
        assert source.kind == "review"
        assert source.target_module == "fault_report"

    def test_review_cannot_start_from_fault_page(self):
        from app.services.action_source import validate_source

        _, error = validate_source("check_result", "审核结果", "fault_report")
        assert error and "不能从fault_report发起" in error

    def test_confirm_can_continue_from_check_result(self):
        from app.services.action_source import validate_source

        source, error = validate_source("fault_report", "确认故障", "check_result")
        assert error is None
        assert source.accepts_receipt is True

    def test_withdraw_allows_both_workbenches(self):
        from app.services.action_source import validate_source

        for origin in ("check_result", "fault_report"):
            source, error = validate_source("check_result", "撤回审核", origin)
            assert error is None
            assert source.kind == "review_withdraw"

    def test_generic_actions_unchanged(self):
        from app.services.action_source import validate_source

        source, error = validate_source("equipment", "确认台账", "equipment")
        assert source is None and error is None


class TestNormalWorkbenchActions:
    def test_review_creates_linked_draft(self):
        entry, message, receipt = _review(2, "c1")
        assert entry["status"] == "审核通过"
        assert "跨模块" in message
        assert receipt["status"] == "committed"
        draft = _drafts_for(2)[0]
        assert draft["receipt_ref"] == receipt["ref"]
        assert draft["status"] == "草稿"

    def test_normal_check_does_not_create_fault(self):
        _review(3, "c2")
        assert _drafts_for(3) == []

    def test_confirm_dispatch_keeps_repair_shape(self):
        _, _, receipt = _review(2, "c3")
        draft = _drafts_for(2)[0]
        repair_before = copy.deepcopy(_store().find("repair_order", 1))
        entry, message, confirmed = _confirm(draft["id"], receipt["ref"]) if False else (None, None, None)
        # 直接确认（不带回执）仍走原格式派单
        from app.services import service_for
        entry, message = service_for("fault_report").run_action(draft["id"], "确认故障")
        assert entry["status"] == "已确认"
        assert "跨模块" in message
        repairs = _store().rows("repair_order")
        new_repair = repairs[-1]
        assert set(new_repair) == set(repair_before)
        assert new_repair["status"] == "草稿"
        assert "由故障上报" in new_repair["备注说明"]

    def test_confirm_with_receipt_dispatches(self):
        _, _, receipt = _review(2, "c4")
        draft = _drafts_for(2)[0]
        entry, message, confirmed = _confirm(draft["id"], receipt["ref"], "c5")
        assert entry["status"] == "已确认"
        assert confirmed["status"] == "dispatched"
        assert _store().find("repair_order", confirmed["repair_entry_id"]) is not None


class TestLateReviewAndWithdraw:
    def test_late_review_after_withdraw_writes_nothing(self):
        from app.services.receipts import receipts

        # 审核请求已受理但还没落库
        pending = receipts.create(
            module="check_result", action="审核结果", kind="review",
            origin="check_result", source_entry_id=5,
            client_action_id="late-1", target_module="fault_report",
            store_token=_store(),
        )
        _, message, withdraw_receipt = _withdraw(None, pending["ref"])
        assert withdraw_receipt["outcome"] == "withdrawn_before_write"

        entry, message, receipt = _review(5, "late-1")
        assert entry is None
        assert "已撤回" in message
        assert _drafts_for(5) == []

    def test_duplicate_review_request_opens_single_draft(self):
        _, _, first = _review(2, "dup")
        _, _, second = _review(2, "dup")
        assert first["ref"] == second["ref"]
        assert len(_drafts_for(2)) == 1

    def test_withdraw_after_commit_blocks_confirm(self):
        _, _, receipt = _review(2, "c6")
        draft = _drafts_for(2)[0]
        _, message, withdraw_receipt = _withdraw(None, receipt["ref"])
        assert withdraw_receipt["outcome"] == "withdrawn"
        assert _store().find("fault_report", draft["id"])["status"] == "已撤回"
        assert _store().find("check_result", 2)["status"] == "待审核"

        entry, message, _ = _confirm(draft["id"], receipt["ref"], "c7")
        assert entry is None
        assert "已撤回" in message
        assert len(_store().rows("repair_order")) == 8

    def test_withdraw_after_dispatch_keeps_repair(self):
        _, _, receipt = _review(2, "c8")
        draft = _drafts_for(2)[0]
        _, _, confirmed = _confirm(draft["id"], receipt["ref"], "c9")
        repair_id = confirmed["repair_entry_id"]
        _, message, withdraw_receipt = _withdraw(None, receipt["ref"])
        assert withdraw_receipt["outcome"] == "dispatch_retained"
        assert withdraw_receipt["effective"] is False
        assert withdraw_receipt["retained_repair_entry_id"] == repair_id
        repair = _store().find("repair_order", repair_id)
        assert repair is not None and repair["status"] == "草稿"
        assert _store().find("fault_report", draft["id"])["status"] == "已确认"

    def test_review_again_after_withdraw_is_allowed(self):
        _, _, receipt = _review(2, "c10")
        _withdraw(None, receipt["ref"])
        entry, message, again = _review(2, "c11")
        assert entry is not None and entry["status"] == "审核通过"
        assert again["status"] == "committed"
        assert len(_drafts_for(2)) == 2


class TestWriteFailure:
    def test_failed_write_leaves_no_confirmable_draft(self):
        from app.services import service_for
        from app.services.action_context import ActionContext

        service = service_for("check_result")
        entry, message, receipt = service.perform_action(
            7,
            "审核结果",
            ActionContext(module="check_result", action="审核结果",
                          origin="check_result", client_action_id="fail-1",
                          simulate_write_failure=True),
        )
        assert entry is None
        assert "写入失败" in message
        assert receipt["status"] == "failed"
        assert receipt["fault_draft_written"] is False
        assert receipt["confirmable"] is False
        assert _drafts_for(7) == []
        assert _store().find("check_result", 7)["status"] == "待审核"

    def test_failed_receipt_cannot_be_confirmed(self):
        from app.services import service_for
        from app.services.action_context import ActionContext

        service = service_for("check_result")
        _, _, receipt = service.perform_action(
            7,
            "审核结果",
            ActionContext(module="check_result", action="审核结果",
                          origin="check_result", client_action_id="fail-2",
                          simulate_write_failure=True),
        )
        entry, message, _ = _confirm(1, receipt["ref"], "fail-3")
        assert entry is None
        assert "没有可确认" in message or "写入失败" in message

    def test_pending_receipt_cannot_be_confirmed(self):
        from app.services.receipts import receipts

        pending = receipts.create(
            module="check_result", action="审核结果", kind="review",
            origin="check_result", source_entry_id=5,
            client_action_id="pend-1", target_module="fault_report",
            store_token=_store(),
        )
        entry, message, _ = _confirm(1, pending["ref"], "pend-2")
        assert entry is None
        assert "尚未写入" in message


class TestFixedRoutes:
    """固定路径不能被 /api/{module} 当成模块名吞掉。"""

    def test_action_receipts_path_resolves_to_receipt_list(self):
        from app.routers import ROUTERS
        from app.routers import auxiliary, resource

        assert ROUTERS[0] is auxiliary and ROUTERS[1] is resource

    def test_receipt_endpoint_registered_on_auxiliary_router(self):
        from app.routers.auxiliary import router

        paths = {route.path for route in router.routes}
        assert "/api/action-receipts" in paths
        assert "/api/action-receipts/open" in paths
        assert "/api/data-flows" in paths

    def test_module_router_does_not_own_fixed_paths(self):
        from app.routers.resource import router

        paths = {route.path for route in router.routes}
        assert "/api/action-receipts" not in paths
        assert "/api/data-flows" not in paths
