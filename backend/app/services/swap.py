"""换位预留领域引擎：测绘口径、既有展位占用、可换入余量与预留生命周期。

规则集中在这里：

1. 场馆规划只给“总余量”（场馆登记可用面积 - 既有展位面积）；换位预留必须走
   **签字齐全的当次生效测绘**，用“测绘可用面积 - 既有展位占用”得到真实余量。
2. 同一展期、同一场馆，**已确认**的换位预留合计不得超过当次生效测绘的余量。
   待确认（仅受理）的预留不占用余量，所以可以同时受理多笔，最终按确认时的
   生效测绘口径逐笔裁决。
3. 受理以 `client_request_id` 幂等：断线重投只返回原来那份预留，不会新建，
   也不会重复占用面积。
4. 放弃只归还该预留自己名下的面积；同一申请人名下的其他预留不受影响。
5. 未获确认或放弃的一方保留原展位。
"""
from __future__ import annotations

import copy
import time
from typing import Any

from app.store import store

PENDING = "待确认"
CONFIRMED = "已确认"
ABANDONED = "已放弃"
REJECTED = "已驳回"

SURVEY_DRAFT = "草稿"
SURVEY_SIGNED = "已签署"
SURVEY_PENDING = "待生效"
SURVEY_SUPERSEDED = "已替代"

MODULE = "swap_reservation"
SURVEY_MODULE = "venue_survey"


# ---------- 基础解析 ----------

def parse_area(value: Any) -> float:
    """把“24”“24㎡”“24平米”等写法统一解析为数字。"""
    text = str(value if value is not None else "").replace("平米", "").replace("㎡", "")
    text = text.replace("m2", "").replace("平方米", "").strip()
    try:
        return float(text)
    except (TypeError, ValueError):
        return 0.0


def _version_key(version: Any) -> tuple[int, ...]:
    """把 v1 / v2.1 / 3 转成可比较的版本元组。"""
    text = str(version or "").strip().lower().lstrip("v")
    parts: list[int] = []
    for chunk in text.replace("-", ".").split("."):
        try:
            parts.append(int(chunk))
        except ValueError:
            parts.append(0)
    return tuple(parts) or (0,)


def _is_signed(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"true", "1", "yes", "y", "是", "已签", "已签字"}


def _now_label() -> str:
    return time.strftime("%Y-%m-%d %H:%M", time.localtime())


def _venue_by_name(venue_name: str) -> dict[str, Any] | None:
    for venue in store.rows("venue"):
        if str(venue.get("场馆名称", "")) == venue_name:
            return venue
    return None


def venue_occupancy(venue_name: str) -> dict[str, Any]:
    """既有展位占用：该场馆下所有已确认展位的面积合计。"""
    booths: list[dict[str, Any]] = []
    total = 0.0
    for booth in store.rows("booth"):
        if str(booth.get("所属区域", "")) != venue_name:
            continue
        if booth.get("status") != "已确认":
            continue
        area = parse_area(booth.get("面积尺寸", "0"))
        total += area
        booths.append({
            "展位编号": booth.get("展位编号", ""),
            "面积": area,
            "status": booth.get("status", ""),
        })
    return {"total": total, "booths": booths}


# ---------- 测绘口径 ----------

def effective_survey(venue_name: str, period: str) -> dict[str, Any] | None:
    """当次生效测绘：同场馆同展期内**签字齐全**的最新版本。

    “签字齐全”是口径成立的实质条件：测绘员把签字齐全的更正结果送回后，它立刻
    成为当次口径，哪怕生效办理（状态翻成已签署、旧版本标记已替代）还在进行。
    未签字的草稿、已被替代的旧版本都不参与。
    """
    candidates = [
        row for row in store.rows(SURVEY_MODULE)
        if str(row.get("场馆名称", "")) == venue_name
        and str(row.get("展期", "")) == period
        and _is_signed(row.get("签字齐全"))
        and row.get("status") not in {SURVEY_DRAFT, SURVEY_SUPERSEDED}
    ]
    if not candidates:
        return None
    return max(
        candidates,
        key=lambda row: (_version_key(row.get("版本", "")), str(row.get("签署时间", "")), int(row.get("id", 0))),
    )


def survey_candidates(venue_name: str, period: str) -> list[dict[str, Any]]:
    """同场馆同展期的全部测绘版本，标注生效 / 待生效 / 草稿 / 已被替代。"""
    survey = effective_survey(venue_name, period)
    effective_id = int(survey.get("id", 0)) if survey else None
    rows = [
        row for row in store.rows(SURVEY_MODULE)
        if str(row.get("场馆名称", "")) == venue_name and str(row.get("展期", "")) == period
    ]
    rows.sort(key=lambda r: _version_key(r.get("版本", "")))
    result: list[dict[str, Any]] = []
    for row in rows:
        item = _survey_public(row)  # type: ignore[arg-type]
        assert item is not None
        item["is_effective"] = int(row.get("id", 0)) == effective_id
        if item["is_effective"]:
            item["口径说明"] = "当次生效测绘"
        elif row.get("status") == SURVEY_SUPERSEDED:
            item["口径说明"] = "已被后续测绘替代"
        elif not _is_signed(row.get("签字齐全")):
            item["口径说明"] = "签字不齐全，不能作为口径"
        elif row.get("status") == SURVEY_PENDING:
            item["口径说明"] = "签字齐全但同展期已有更新版本，本版不参与裁决"
        else:
            item["口径说明"] = "已有更新的签字版本，本版不参与裁决"
        result.append(item)
    return result


def _survey_public(row: dict[str, Any] | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return {
        "id": row.get("id"),
        "测绘编号": row.get("测绘编号", ""),
        "场馆名称": row.get("场馆名称", ""),
        "展期": row.get("展期", ""),
        "版本": row.get("版本", ""),
        "测绘可用面积": parse_area(row.get("测绘可用面积")),
        "签字齐全": _is_signed(row.get("签字齐全")),
        "签署时间": row.get("签署时间", ""),
        "status": row.get("status", ""),
    }


def list_surveys(venue_name: str | None = None, period: str | None = None) -> list[dict[str, Any]]:
    rows = list(store.rows(SURVEY_MODULE))
    if venue_name:
        rows = [r for r in rows if str(r.get("场馆名称", "")) == venue_name]
    if period:
        rows = [r for r in rows if str(r.get("展期", "")) == period]
    rows.sort(key=lambda r: (str(r.get("场馆名称", "")), _version_key(r.get("版本", "")), int(r.get("id", 0))))
    return [_survey_public(r) for r in rows]  # type: ignore[misc]


def _supersede_others(venue_name: str, period: str, keep_id: int) -> list[dict[str, Any]]:
    superseded: list[dict[str, Any]] = []
    for row in store.rows(SURVEY_MODULE):
        if int(row.get("id", 0)) == keep_id:
            continue
        if str(row.get("场馆名称", "")) != venue_name or str(row.get("展期", "")) != period:
            continue
        if row.get("status") == SURVEY_SIGNED:
            before = copy.deepcopy(row)
            row["status"] = SURVEY_SUPERSEDED
            row["pending"] = False
            store.event_log.record(
                module=SURVEY_MODULE,
                entry_id=int(row.get("id", 0)),
                action="测绘被替代",
                before=before,
                after=copy.deepcopy(row),
                extra={"venue": venue_name, "period": period, "superseded_by": keep_id},
            )
            superseded.append(_survey_public(row))  # type: ignore[arg-type]
    return superseded


def _enforce_confirmed_limit(venue_name: str, period: str) -> list[dict[str, Any]]:
    """测绘口径变化后守住“已确认合计 ≤ 当次生效测绘余量”。

    按确认先后保留能放下的预留；放不下的确认回退为待确认并标记异常，
    由策展人重新裁决或放弃。这样无论“确认换入”和“测绘更新”谁先办完，
    最终都不会留下超出新口径的已确认预留。
    """
    snapshot = capacity_snapshot(venue_name, period)
    limit = snapshot["measured_remaining"]
    if limit is None:
        return []

    confirmed = sorted(
        snapshot["confirmed_reservations"],
        key=lambda r: (str(r.get("确认时间", "")), int(r.get("id", 0))),
    )
    running = 0.0
    rolled: list[dict[str, Any]] = []
    for row in confirmed:
        area = parse_area(row.get("换入面积"))
        if running + area <= limit + 1e-9:
            running += area
            continue
        before = copy.deepcopy(row)
        row["status"] = PENDING
        row["pending"] = True
        row["abnormal"] = True
        row["受理结论"] = (
            f"当次生效测绘余量 {limit}㎡ 不足，已确认换入被回退，需重新裁决或放弃"
        )
        store.event_log.record(
            module=MODULE,
            entry_id=int(row.get("id", 0)),
            action="测绘生效-回退超限预留",
            before=before,
            after=copy.deepcopy(row),
            extra={
                "venue": venue_name,
                "period": period,
                "limit": limit,
                "area": area,
                "retained_booth": row.get("原展位", ""),
            },
        )
        rolled.append(row)
    return rolled


def activate_survey(survey_id: int) -> dict[str, Any]:
    """完成测绘的生效办理（状态翻成已签署、旧版本标记已替代）。

    签字齐全的测绘在送回时就已经是裁决口径；这里补完流程手续，并把因口径变化
    而超出新余量的已确认预留回退为待确认。
    """
    survey = store.find(SURVEY_MODULE, survey_id)
    if survey is None:
        return {"ok": False, "reason": f"测绘 {survey_id} 不存在"}

    if not _is_signed(survey.get("签字齐全")):
        return {
            "ok": False,
            "reason": f"测绘 {survey.get('测绘编号', survey_id)} 签字不齐全，不能作为换位预留的生效口径",
        }

    venue_name = str(survey.get("场馆名称", ""))
    period = str(survey.get("展期", ""))
    if not venue_name or not period:
        return {"ok": False, "reason": "测绘缺少场馆名称或展期，不能生效"}

    is_latest = effective_survey(venue_name, period) is not None and int(
        effective_survey(venue_name, period).get("id", 0)) == survey_id
    if not is_latest:
        return {
            "ok": False,
            "reason": f"测绘 {survey.get('测绘编号', survey_id)} 不是该展期最新的签字版本，不能成为生效口径",
        }

    if survey.get("status") == SURVEY_SIGNED:
        return {
            "ok": True,
            "reason": "该测绘已完成生效办理",
            "survey": _survey_public(survey),
            "superseded": [],
            "rolled_back": [],
            "idempotent": True,
        }

    before = copy.deepcopy(survey)
    survey["status"] = SURVEY_SIGNED
    survey["pending"] = False
    if not str(survey.get("签署时间", "")).strip():
        survey["签署时间"] = time.strftime("%Y-%m-%d", time.localtime())
    superseded = _supersede_others(venue_name, period, survey_id)
    rolled_back = _enforce_confirmed_limit(venue_name, period)
    snapshot = capacity_snapshot(venue_name, period)
    store.event_log.record(
        module=SURVEY_MODULE,
        entry_id=survey_id,
        action="测绘生效",
        before=before,
        after=copy.deepcopy(survey),
        extra={
            "venue": venue_name,
            "period": period,
            "superseded": [item.get("测绘编号") for item in superseded],
            "rolled_back": [item.get("受理编号") for item in rolled_back],
            "measured_remaining": snapshot["measured_remaining"],
            "confirmed_area": snapshot["confirmed_area"],
        },
    )
    return {
        "ok": True,
        "reason": f"测绘 {survey.get('测绘编号', survey_id)} {survey.get('版本', '')} 已生效"
                  + (f"，替代 {len(superseded)} 份旧测绘" if superseded else "")
                  + (
                      f"；已确认换位中 {len(rolled_back)} 笔超出新口径余量 {snapshot['measured_remaining']}㎡，"
                      f"已回退为待确认"
                      if rolled_back else ""
                  ),
        "survey": _survey_public(survey),
        "superseded": superseded,
        "rolled_back": rolled_back,
        "capacity": snapshot,
    }


def submit_survey(values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
    """登记一份测绘结果；签字齐全的一经登记即成为生效口径。"""
    venue_name = str(values.get("场馆名称", "")).strip()
    period = str(values.get("展期", "")).strip()
    area = parse_area(values.get("测绘可用面积"))
    signed = _is_signed(values.get("签字齐全"))

    errors: list[str] = []
    if not venue_name:
        errors.append("缺少场馆名称")
    elif _venue_by_name(venue_name) is None:
        errors.append(f"场馆 {venue_name} 不存在")
    if not period:
        errors.append("缺少展期")
    if area <= 0:
        errors.append("测绘可用面积必须大于0")
    if errors:
        return None, errors

    existing = [
        row for row in store.rows(SURVEY_MODULE)
        if str(row.get("场馆名称", "")) == venue_name and str(row.get("展期", "")) == period
    ]
    version = str(values.get("版本") or f"v{len(existing) + 1}")
    survey_id = store.next_id(SURVEY_MODULE)
    entry = {
        "id": survey_id,
        # 签字齐全的测绘送回即为口径，状态先落“待生效”，由确认测绘补完手续。
        "status": SURVEY_PENDING if signed else SURVEY_DRAFT,
        "pending": signed,
        "abnormal": False,
        "测绘编号": str(values.get("测绘编号") or f"SURV-{time.strftime('%Y')}-{survey_id:04d}"),
        "场馆名称": venue_name,
        "展期": period,
        "测绘可用面积": area,
        "版本": version,
        "签字齐全": signed,
        "签署时间": str(values.get("签署时间") or (time.strftime("%Y-%m-%d") if signed else "")),
        "登记编号": f"SURV-{survey_id:04d}",
        "负责人": str(values.get("负责人") or "测绘组"),
        "生效版本": version,
        "备注说明": str(values.get("备注说明") or ""),
    }
    store.rows(SURVEY_MODULE).append(entry)

    superseded: list[dict[str, Any]] = []
    if signed:
        superseded = _supersede_others(venue_name, period, survey_id)
    rolled_back = _enforce_confirmed_limit(venue_name, period) if signed else []

    store.event_log.record(
        module=SURVEY_MODULE,
        entry_id=survey_id,
        action="登记测绘",
        after=copy.deepcopy(entry),
        extra={
            "signed": signed,
            "superseded": [item.get("测绘编号") for item in superseded],
            "rolled_back": [item.get("受理编号") for item in rolled_back],
        },
    )
    return entry, []


# ---------- 余量视图 ----------

def _reservations_for(venue_name: str, period: str) -> list[dict[str, Any]]:
    return [
        row for row in store.rows(MODULE)
        if str(row.get("场馆名称", "")) == venue_name and str(row.get("展期", "")) == period
    ]


def capacity_snapshot(venue_name: str, period: str) -> dict[str, Any]:
    """场馆 + 展期的换位容量快照。"""
    venue = _venue_by_name(venue_name)
    survey = effective_survey(venue_name, period)
    occupancy = venue_occupancy(venue_name)
    reservations = _reservations_for(venue_name, period)

    confirmed = [r for r in reservations if r.get("status") == CONFIRMED]
    pending = [r for r in reservations if r.get("status") == PENDING]
    abandoned = [r for r in reservations if r.get("status") == ABANDONED]
    confirmed_area = round(sum(parse_area(r.get("换入面积")) for r in confirmed), 2)

    survey_area = parse_area(survey.get("测绘可用面积")) if survey else None
    measured_remaining = round(survey_area - occupancy["total"], 2) if survey_area is not None else None
    available = round(measured_remaining - confirmed_area, 2) if measured_remaining is not None else None

    # 场馆规划里能看到的总余量，仅用于对比：它没有扣除测绘约束。
    venue_total_remaining = None
    if venue is not None:
        venue_total_remaining = round(parse_area(venue.get("可用面积")) - occupancy["total"], 2)

    return {
        "场馆名称": venue_name,
        "展期": period,
        "venue": venue,
        "effective_survey": _survey_public(survey),
        "survey_area": survey_area,
        "existing_occupancy": occupancy,
        "measured_remaining": measured_remaining,
        "confirmed_reservations": confirmed,
        "confirmed_area": confirmed_area,
        "pending_reservations": pending,
        "pending_area": round(sum(parse_area(r.get("换入面积")) for r in pending), 2),
        "abandoned_count": len(abandoned),
        "available_for_swap": available,
        "over_confirmed": bool(measured_remaining is not None and confirmed_area > measured_remaining),
        "venue_total_remaining": venue_total_remaining,
        "has_effective_survey": survey is not None,
    }


def _period_pairs(venue_name: str | None = None, period: str | None = None) -> list[tuple[str, str]]:
    pairs: set[tuple[str, str]] = set()
    for row in store.rows(SURVEY_MODULE):
        pairs.add((str(row.get("场馆名称", "")), str(row.get("展期", ""))))
    for row in store.rows(MODULE):
        pairs.add((str(row.get("场馆名称", "")), str(row.get("展期", ""))))
    # 默认把当前已确认排期也带出来，便于没有测绘的场馆显示“缺测绘”。
    for row in store.rows("schedule"):
        if row.get("status") != "已确认":
            continue
        event = str(row.get("活动名称", ""))
        for venue in store.rows("venue"):
            if venue.get("status") == "已确认":
                pairs.add((str(venue.get("场馆名称", "")), event))

    result = sorted(pairs)
    if venue_name:
        result = [p for p in result if p[0] == venue_name]
    if period:
        result = [p for p in result if p[1] == period]
    return result


def swap_view(venue_name: str | None = None, period: str | None = None) -> dict[str, Any]:
    """“可换入展位”视图：每个场馆/展期一条容量结论。"""
    snapshots = [capacity_snapshot(v, p) for v, p in _period_pairs(venue_name, period)]
    return {
        "items": snapshots,
        "total": len(snapshots),
        "generated_at": _now_label(),
    }


# ---------- 预留生命周期 ----------

def _find_reservation(reservation_id: int) -> dict[str, Any] | None:
    return store.find(MODULE, reservation_id)


def _retained_booth(reservation: dict[str, Any]) -> dict[str, Any] | None:
    booth_no = str(reservation.get("原展位", ""))
    booth = store.find_booth(booth_no) if booth_no else None
    if booth is None:
        return None
    return {
        "展位编号": booth.get("展位编号", ""),
        "面积": parse_area(booth.get("面积尺寸", "0")),
        "所属区域": booth.get("所属区域", ""),
        "status": booth.get("status", ""),
    }


def _find_survey_by_label(label: str) -> dict[str, Any] | None:
    for row in store.rows(SURVEY_MODULE):
        if str(row.get("测绘编号", "")) == label:
            return row
    return None


def evaluate_reservation(reservation: dict[str, Any]) -> dict[str, Any]:
    """单笔预留的裁决视图：能否确认、依据哪份测绘、办不成保留哪个展位。"""
    venue_name = str(reservation.get("场馆名称", ""))
    period = str(reservation.get("展期", ""))
    snapshot = capacity_snapshot(venue_name, period)
    survey = snapshot["effective_survey"]
    status = str(reservation.get("status", ""))
    area = parse_area(reservation.get("换入面积"))

    confirmed_others = round(sum(
        parse_area(r.get("换入面积"))
        for r in snapshot["confirmed_reservations"]
        if int(r.get("id", 0)) != int(reservation.get("id", 0))
    ), 2)
    available_for_this = None
    if snapshot["measured_remaining"] is not None:
        available_for_this = round(snapshot["measured_remaining"] - confirmed_others, 2)

    can_confirm = False
    reason = ""
    if status == CONFIRMED:
        reason = f"已确认，占用当次生效测绘 {snapshot['confirmed_area']}㎡ 中的 {area}㎡"
    elif status == ABANDONED:
        reason = "已放弃换位，面积已按本预留归还"
    elif status == REJECTED:
        reason = "已驳回，不再占用余量"
    elif survey is None:
        reason = f"{venue_name} · {period} 尚无签字齐全的生效测绘，不能确认换位"
    elif area <= 0:
        reason = "换入面积必须大于0"
    elif available_for_this is not None and area > available_for_this:
        shortfall = round(area - available_for_this, 2)
        reason = (
            f"当次生效测绘 {survey['测绘编号']}（{survey['版本']}）余量 {available_for_this}㎡，"
            f"不足本次换入 {area}㎡，缺 {shortfall}㎡"
        )
    else:
        can_confirm = True
        reason = f"可按当次生效测绘 {survey['测绘编号']}（{survey['版本']}）确认"

    linked = _find_survey_by_label(str(reservation.get("关联测绘", "")))
    linked_public = _survey_public(linked)
    if linked_public is not None:
        linked_public["is_effective"] = bool(
            survey is not None and int(survey.get("id", 0)) == int(linked.get("id", 0))
        )

    retained = _retained_booth(reservation)
    return {
        "reservation": {**reservation},
        "受理编号": reservation.get("受理编号", ""),
        "status": status,
        "can_confirm": can_confirm,
        "decision_reason": reason,
        "effective_survey": survey,
        "linked_survey": linked_public,
        "linked_survey_effective": bool(linked_public and linked_public.get("is_effective")),
        "available_for_this": available_for_this,
        "shortfall": round(area - available_for_this, 2) if available_for_this is not None and area > available_for_this else 0,
        "retained_booth": retained,
        "retained_booth_note": (
            f"未确认/放弃后仍保留原展位 {retained['展位编号']}（{retained['面积']}㎡）"
            if retained else "原展位已不存在，请人工核对"
        ),
        "measured_remaining": snapshot["measured_remaining"],
        "confirmed_area": snapshot["confirmed_area"],
    }


def issue_reservation(values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str], bool]:
    """受理换入申请并发放预留。返回 (预留, 错误列表, 是否复用原预留)。"""
    request_id = str(values.get("client_request_id") or "").strip()

    # 断线重投：同一个请求号只认第一次受理的那份预留，不新建、不重复占量。
    if request_id:
        for row in store.rows(MODULE):
            if str(row.get("client_request_id", "")) == request_id:
                return row, [], True

    venue_name = str(values.get("场馆名称", "")).strip()
    period = str(values.get("展期", "")).strip()
    applicant = str(values.get("申请人", "")).strip()
    booth_no = str(values.get("原展位", "")).strip()
    area = parse_area(values.get("换入面积"))

    errors: list[str] = []
    venue = _venue_by_name(venue_name)
    if not venue_name:
        errors.append("缺少场馆名称")
    elif venue is None:
        errors.append(f"场馆 {venue_name} 不存在")
    if not period:
        errors.append("缺少展期")
    if not applicant:
        errors.append("缺少申请人")
    if not booth_no:
        errors.append("缺少原展位")
    booth = store.find_booth(booth_no) if booth_no else None
    if booth_no and booth is None:
        errors.append(f"原展位 {booth_no} 不存在")
    elif booth is not None and venue_name and str(booth.get("所属区域", "")) != venue_name:
        errors.append(f"原展位 {booth_no} 不属于 {venue_name}")
    if area <= 0:
        errors.append("换入面积必须大于0")
    if venue_name and period and effective_survey(venue_name, period) is None:
        errors.append(f"{venue_name} · {period} 尚无签字齐全的生效测绘，不能发放换位预留")
    if errors:
        return None, errors, False

    snapshot = capacity_snapshot(venue_name, period)
    survey = snapshot["effective_survey"]
    assert survey is not None
    available = snapshot["available_for_swap"]
    over = available is not None and area > available

    reservation_id = store.next_id(MODULE)
    entry = {
        "id": reservation_id,
        "status": PENDING,
        "pending": True,
        "abnormal": over,
        "受理编号": str(values.get("受理编号") or f"SWAP-{time.strftime('%Y')}-{reservation_id:04d}"),
        "场馆名称": venue_name,
        "展期": period,
        "申请人": applicant,
        "原展位": booth_no,
        "换入面积": area,
        "关联测绘": survey["测绘编号"],
        "关联测绘id": survey["id"],
        "client_request_id": request_id or f"auto-{reservation_id}-{int(time.time() * 1000)}",
        "申请时间": _now_label(),
        "确认时间": "",
        "确认测绘": "",
        "放弃时间": "",
        "受理结论": "超出当前余量，待测绘复核" if over else "可确认",
        "保留展位": booth_no,
        "备注说明": str(values.get("备注说明") or ""),
    }
    store.rows(MODULE).append(entry)

    store.event_log.record(
        module=MODULE,
        entry_id=reservation_id,
        action="受理换位申请",
        after=copy.deepcopy(entry),
        extra={
            "venue": venue_name,
            "period": period,
            "client_request_id": entry["client_request_id"],
            "survey": survey["测绘编号"],
            "available_before": available,
        },
    )
    return entry, [], False


def confirm_reservation(reservation_id: int) -> dict[str, Any]:
    """按确认时的生效测绘复核余量，通过后才计入已确认合计。"""
    reservation = _find_reservation(reservation_id)
    if reservation is None:
        return {"ok": False, "reason": f"换位预留 {reservation_id} 不存在"}

    if reservation.get("status") == CONFIRMED:
        return {
            "ok": True,
            "reason": "该预留已确认，重复提交沿用原确认结果",
            "reservation": reservation,
            "evaluation": evaluate_reservation(reservation),
            "idempotent": True,
        }
    if reservation.get("status") == ABANDONED:
        return {"ok": False, "reason": "该预留已放弃，不能再次确认"}
    if reservation.get("status") == REJECTED:
        return {"ok": False, "reason": "该预留已驳回，不能再次确认"}

    evaluation = evaluate_reservation(reservation)
    if not evaluation["can_confirm"]:
        reservation["abnormal"] = True
        reservation["受理结论"] = evaluation["decision_reason"]
        return {
            "ok": False,
            "reason": evaluation["decision_reason"],
            "reservation": reservation,
            "evaluation": evaluation,
        }

    survey = evaluation["effective_survey"]
    before = copy.deepcopy(reservation)
    reservation["status"] = CONFIRMED
    reservation["pending"] = False
    reservation["abnormal"] = False
    reservation["确认时间"] = _now_label()
    reservation["确认测绘"] = str(survey.get("测绘编号", "")) if survey else ""
    reservation["受理结论"] = f"已确认（依据 {reservation['确认测绘']}）"

    store.event_log.record(
        module=MODULE,
        entry_id=reservation_id,
        action="确认换位",
        before=before,
        after=copy.deepcopy(reservation),
        extra={
            "venue": reservation.get("场馆名称", ""),
            "period": reservation.get("展期", ""),
            "survey": reservation.get("确认测绘", ""),
            "area": parse_area(reservation.get("换入面积")),
        },
    )
    snapshot = capacity_snapshot(str(reservation.get("场馆名称", "")), str(reservation.get("展期", "")))
    return {
        "ok": True,
        "reason": f"{reservation.get('受理编号', '')} 已确认，占用 {parse_area(reservation.get('换入面积'))}㎡",
        "reservation": reservation,
        "evaluation": evaluate_reservation(reservation),
        "capacity": snapshot,
    }


def abandon_reservation(reservation_id: int) -> dict[str, Any]:
    """放弃换位：只归还本预留自己名下的面积。"""
    reservation = _find_reservation(reservation_id)
    if reservation is None:
        return {"ok": False, "reason": f"换位预留 {reservation_id} 不存在"}

    if reservation.get("status") == ABANDONED:
        return {
            "ok": True,
            "reason": "该预留已放弃，重复提交沿用原结果",
            "released_area": 0,
            "reservation": reservation,
            "idempotent": True,
        }
    if reservation.get("status") == REJECTED:
        return {"ok": False, "reason": "该预留已驳回，无需放弃"}

    was_confirmed = reservation.get("status") == CONFIRMED
    released = parse_area(reservation.get("换入面积")) if was_confirmed else 0.0
    before = copy.deepcopy(reservation)
    reservation["status"] = ABANDONED
    reservation["pending"] = False
    reservation["abnormal"] = False
    reservation["放弃时间"] = _now_label()
    reservation["受理结论"] = (
        f"已放弃，仅归还本预留 {released}㎡" if was_confirmed else "已放弃受理，原本未占用余量"
    )

    store.event_log.record(
        module=MODULE,
        entry_id=reservation_id,
        action="放弃换位",
        before=before,
        after=copy.deepcopy(reservation),
        extra={
            "venue": reservation.get("场馆名称", ""),
            "period": reservation.get("展期", ""),
            "released_area": released,
            "applicant": reservation.get("申请人", ""),
        },
    )
    snapshot = capacity_snapshot(str(reservation.get("场馆名称", "")), str(reservation.get("展期", "")))
    return {
        "ok": True,
        "reason": (
            f"{reservation.get('受理编号', '')} 已放弃，归还本预留 {released}㎡"
            if was_confirmed else f"{reservation.get('受理编号', '')} 已放弃受理，未占用余量"
        ),
        "released_area": released,
        "reservation": reservation,
        "capacity": snapshot,
        "retained_booth": _retained_booth(reservation),
    }


def reservation_sheet(reservation_id: int) -> dict[str, Any]:
    """重新打开一张换位单：关联测绘、生效测绘、能否确认、保留展位一次看全。"""
    reservation = _find_reservation(reservation_id)
    if reservation is None:
        return {"ok": False, "reason": f"换位预留 {reservation_id} 不存在"}
    evaluation = evaluate_reservation(reservation)
    snapshot = capacity_snapshot(
        str(reservation.get("场馆名称", "")), str(reservation.get("展期", "")))
    return {
        "ok": True,
        "reservation": reservation,
        "evaluation": evaluation,
        "capacity": snapshot,
        "retained_booth": evaluation["retained_booth"],
        "confirmable": evaluation["can_confirm"],
    }


def swap_board(venue_name: str | None = None, period: str | None = None) -> dict[str, Any]:
    """两位策展人同屏对照：两份预留各自能否确认、依据哪份测绘、保留哪个展位。"""
    reservations = list(store.rows(MODULE))
    if venue_name:
        reservations = [r for r in reservations if str(r.get("场馆名称", "")) == venue_name]
    if period:
        reservations = [r for r in reservations if str(r.get("展期", "")) == period]
    reservations.sort(key=lambda r: int(r.get("id", 0)))

    evaluations = [evaluate_reservation(r) for r in reservations]
    snapshots = [
        capacity_snapshot(v, p)
        for v, p in {(
            str(r.get("场馆名称", "")), str(r.get("展期", ""))) for r in reservations}
    ]
    snapshots.sort(key=lambda s: (s["场馆名称"], s["展期"]))

    return {
        "items": evaluations,
        "total": len(evaluations),
        "confirmable_count": sum(1 for e in evaluations if e["can_confirm"]),
        "pending_count": sum(1 for e in evaluations if e["status"] == PENDING),
        "capacities": snapshots,
        "generated_at": _now_label(),
    }
