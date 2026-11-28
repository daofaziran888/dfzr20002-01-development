"""换位预留路由：可换入展位视图、测绘口径、预留受理/确认/放弃。"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, HTTPException, Query

from app.services import swap

swap_router = APIRouter(prefix="/api/swap", tags=["换位预留"])


def _values(payload: Any) -> dict[str, Any]:
    if isinstance(payload, dict) and isinstance(payload.get("values"), dict):
        return payload["values"]
    if isinstance(payload, dict):
        return payload
    return {}


@swap_router.get("/availability")
def availability(
    venue: str | None = Query(default=None),
    period: str | None = Query(default=None),
) -> dict[str, Any]:
    """新增“可换入展位”视图：按生效测绘和既有展位占用计算可换入余量。"""
    return swap.swap_view(venue, period)


@swap_router.get("/surveys")
def surveys(
    venue: str | None = Query(default=None),
    period: str | None = Query(default=None),
) -> dict[str, Any]:
    """测绘版本口径：哪份生效、哪份待生效、哪份已被替代。"""
    items = swap.list_surveys(venue, period)
    for item in items:
        item["is_effective"] = False
        if item["场馆名称"] and item["展期"]:
            effective = swap.effective_survey(item["场馆名称"], item["展期"])
            item["is_effective"] = bool(effective and int(effective.get("id", 0)) == int(item.get("id", 0)))
    return {"items": items, "total": len(items)}


@swap_router.get("/surveys/compare")
def compare_surveys(
    venue: str = Query(...),
    period: str = Query(...),
) -> dict[str, Any]:
    """同一场馆/展期的测绘版本对比：哪个口径真正开始生效。"""
    return {
        "场馆名称": venue,
        "展期": period,
        "items": swap.survey_candidates(venue, period),
        "capacity": swap.capacity_snapshot(venue, period),
    }


@swap_router.post("/surveys")
def submit_survey(payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    """登记测绘结果；签字齐全的测绘会替代同场馆同展期旧口径。"""
    entry, errors = swap.submit_survey(_values(payload))
    if errors:
        return {"ok": False, "message": "；".join(errors), "entry": None}
    return {"ok": True, "message": "测绘已登记", "entry": entry}


@swap_router.post("/surveys/{survey_id}/activate")
def activate_survey(survey_id: int) -> dict[str, Any]:
    """完成测绘生效办理；签字不齐全的草稿会被拒绝。"""
    result = swap.activate_survey(survey_id)
    if not result["ok"]:
        raise HTTPException(status_code=400, detail=result["reason"])
    return result


@swap_router.get("/reservations")
def reservations(
    venue: str | None = Query(default=None),
    period: str | None = Query(default=None),
) -> dict[str, Any]:
    """两位策展人同屏对照换位单。"""
    return swap.swap_board(venue, period)


@swap_router.get("/reservations/{reservation_id}")
def reservation_sheet(reservation_id: int) -> dict[str, Any]:
    """重新打开一张换位单。"""
    result = swap.reservation_sheet(reservation_id)
    if not result["ok"]:
        raise HTTPException(status_code=404, detail=result["reason"])
    return result


@swap_router.post("/reservations")
def issue_reservation(payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    """受理换入申请并发放预留；client_request_id 用于断线重投。"""
    entry, errors, reused = swap.issue_reservation(_values(payload))
    if errors:
        return {"ok": False, "message": "；".join(errors), "entry": None, "reused": False}
    message = (
        f"已沿用原预留，受理编号 {entry.get('受理编号', '')}"
        if reused else f"换位申请已受理，受理编号 {entry.get('受理编号', '')}"
    )
    return {
        "ok": True,
        "message": message,
        "entry": entry,
        "reused": reused,
        "evaluation": swap.evaluate_reservation(entry),
    }


@swap_router.post("/reservations/{reservation_id}/confirm")
def confirm_reservation(reservation_id: int) -> dict[str, Any]:
    """按确认时的当次生效测绘复核余量后确认换入。"""
    result = swap.confirm_reservation(reservation_id)
    if not result["ok"]:
        raise HTTPException(status_code=400, detail=result["reason"])
    return result


@swap_router.post("/reservations/{reservation_id}/abandon")
def abandon_reservation(reservation_id: int) -> dict[str, Any]:
    """放弃换位，只归还本预留名下的面积。"""
    result = swap.abandon_reservation(reservation_id)
    if not result["ok"]:
        raise HTTPException(status_code=400, detail=result["reason"])
    return result
