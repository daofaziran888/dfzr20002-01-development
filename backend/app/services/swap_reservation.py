"""场馆测绘与换位预留领域服务：把测绘/预留作为资源模块暴露，业务规则委托给换位引擎。"""
from __future__ import annotations

from typing import Any

from app.services import swap
from app.services.base import BaseModuleService
from app.store import store


class VenueSurveyService(BaseModuleService):
    MODULE = "venue_survey"
    ENTITY = "测绘结果"
    OPERATION_TERM = "确认测绘"
    LIST_FIELDS = ["测绘编号", "场馆名称", "展期", "测绘可用面积", "版本", "签字齐全", "签署时间", "登记编号", "负责人", "备注说明"]
    REQUIRED_FIELDS = ["场馆名称", "展期", "测绘可用面积"]
    STATUS_ORDER = ["草稿", "待生效", "已签署", "已替代"]
    ACTION_RULES = {"确认测绘": "已签署", "提交签署": "待生效", "撤回记录": "已替代"}
    NEGATIVE_ACTIONS = []
    RELATED_MODULES = ["venue", "booth"]

    def validate_entry(self, values: dict[str, Any]) -> list[str]:
        _, errors = swap.submit_survey(values)
        return errors

    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        return swap.submit_survey(values)

    def validate_action(self, entry_id: int, action: str) -> tuple[bool, str]:
        if action == "确认测绘":
            entry = store.find(self.MODULE, entry_id)
            if entry is None:
                return False, "测绘不存在"
            if not swap._is_signed(entry.get("签字齐全")):
                return False, "测绘签字不齐全，不能生效"
        return True, ""

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        if action == "确认测绘":
            result = swap.activate_survey(entry_id)
            if not result["ok"]:
                return None, result["reason"]
            return store.find(self.MODULE, entry_id), result["reason"]
        if action == "提交签署":
            entry = store.find(self.MODULE, entry_id)
            if entry is None:
                return None, f"测绘 {entry_id} 不存在"
            entry["签字齐全"] = True
            entry["status"] = "待生效"
            entry["pending"] = True
            return entry, "测绘已提交签署，等待生效办理"
        return super().run_action(entry_id, action)

    def domain_snapshot(self) -> dict[str, Any]:
        base = super().domain_snapshot()
        rows = store.rows(self.MODULE)
        base["effective_count"] = sum(1 for r in rows if r.get("status") == "已签署")
        base["unsigned_count"] = sum(1 for r in rows if not swap._is_signed(r.get("签字齐全")))
        return base


class SwapReservationService(BaseModuleService):
    MODULE = "swap_reservation"
    ENTITY = "换位预留"
    OPERATION_TERM = "确认换入"
    LIST_FIELDS = ["受理编号", "场馆名称", "展期", "申请人", "原展位", "换入面积", "关联测绘", "确认测绘", "保留展位", "备注说明"]
    REQUIRED_FIELDS = ["场馆名称", "展期", "申请人", "原展位", "换入面积"]
    STATUS_ORDER = ["待确认", "已确认", "已放弃", "已驳回"]
    ACTION_RULES = {"确认换入": "已确认", "放弃换位": "已放弃", "驳回申请": "已驳回"}
    NEGATIVE_ACTIONS = []
    RELATED_MODULES = ["venue_survey", "booth"]

    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        entry, errors, _ = swap.issue_reservation(values)
        return entry, errors

    def validate_action(self, entry_id: int, action: str) -> tuple[bool, str]:
        if action == "确认换入":
            entry = store.find(self.MODULE, entry_id)
            if entry is None:
                return False, "换位预留不存在"
            evaluation = swap.evaluate_reservation(entry)
            if not evaluation["can_confirm"]:
                return False, evaluation["decision_reason"]
        return True, ""

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        if action == "确认换入":
            result = swap.confirm_reservation(entry_id)
            if not result["ok"]:
                return None, result["reason"]
            return store.find(self.MODULE, entry_id), result["reason"]
        if action == "放弃换位":
            result = swap.abandon_reservation(entry_id)
            if not result["ok"]:
                return None, result["reason"]
            return store.find(self.MODULE, entry_id), result["reason"]
        return super().run_action(entry_id, action)

    def domain_snapshot(self) -> dict[str, Any]:
        base = super().domain_snapshot()
        rows = store.rows(self.MODULE)
        base["confirmed_area"] = round(sum(
            swap.parse_area(r.get("换入面积")) for r in rows if r.get("status") == "已确认"
        ), 2)
        base["pending_count"] = sum(1 for r in rows if r.get("status") == "待确认")
        return base
