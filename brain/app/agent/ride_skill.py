"""乘客打车编排：收槽位 → 搜点 → 预估 → 确认下单 → 查单/取消。

分层（对照商品售卖 product_skill）：
  外层模型菜单只有两个名字：
    ride_hail  — 加载 brain/skills/ride-hail/SKILL.md（场景提示词）
    rideHail   — 本文件状态机；内部再调 limbs 原子 MCP
  原子 MCP（searchRidePoi / estimateRide / createRideOrder / queryRideOrder / cancelRideOrder）
    记在 INTERNAL_MCP_TOOLS，不进外层菜单，避免模型跳步直接下单。

状态与槽位放在进程内 ``_PENDING[session_id]``，不写进对话记忆：
  origin/dest 文本与 poi_id、estimate_token、order_id、stage。
  行程是否接单/到达/完成，一律以 reality 查单为准，不用上一轮助手话术推断。

乘客编号复用演示配置 LIMBS_TEST_DRIVER_NO，服务端注入，禁止向用户索要。
点卡走 client_event 旁路；短回复在流程进行中也可文本旁路，减少模型猜 action。
"""

from __future__ import annotations

import json
import logging
import os
import re
from typing import Any

from langchain_core.tools import tool

from app.agent.skills import _call_limbs, get_current_session_id

logger = logging.getLogger("brain.ride")

# 本轮用户原话。编排可能把「多少钱」改写成「的打车费用」再喂模型；
# 抽槽必须用气泡原话，否则终点会变成「国贸的打车」。
_CURRENT_USER_TEXT: str = ""


def set_current_ride_user_text(text: str) -> None:
    """由 chat 入口写入本轮用户原话，供 rideHail 抽槽。"""
    global _CURRENT_USER_TEXT
    _CURRENT_USER_TEXT = (text or "").strip()
    if _CURRENT_USER_TEXT:
        logger.info("[打车] 记录本轮原话 | text=%r", _CURRENT_USER_TEXT[:80])


def get_current_ride_user_text() -> str:
    return _CURRENT_USER_TEXT

# ---------------------------------------------------------------------------
# 会话级状态。Java 对照：ConcurrentHashMap<sessionId, RidePending>
# 进程重启会丢，演示可接受；真实行程仍在 reality 的 ride_order 表。
# ---------------------------------------------------------------------------
_PENDING: dict[str, dict[str, Any]] = {}
# 本轮要推给 SSE 的卡片；consume 取走即清空，避免下一轮重复推。
_OPTIONS: dict[str, list[dict[str, Any]]] = {}

_ACTIONS = frozenset(
    {"start", "select_poi", "estimate", "confirm", "query", "cancel", "cancel_confirm"}
)

# 只询价、不叫车。命中后 quote_only=True，预估卡不带「确认叫车」。
_QUOTE_RE = re.compile(r"多少钱|询价|预估|价格|费用")
# 用户明确要下单。选车型不等于确认，必须再走 confirm。
_CONFIRM_RE = re.compile(r"确认叫车|确认下单|就这个|叫吧|下单吧|帮我叫")
# 「取消订单」在退款路由里也是关键词；打车 pending 占用会话时由本状态机接手。
_CANCEL_RE = re.compile(r"取消(叫车|订单|行程)?|不打了|不用了")
_QUERY_RE = re.compile(r"司机|到哪|订单|行程|查一下|多久到")
_HERE_RE = re.compile(r"当前位置|我的位置|我在这儿|我在这里|这里出发")
_FROM_TO_RE = re.compile(r"从(?P<origin>.+?)(?:到|去)(?P<dest>.+)")
# 「去」单独出现时要求前面有打车/叫车，避免把「回去」「去年」误当成终点。
_GO_RE = re.compile(r"(?:打车去|叫车去|(?<![回])去)(?P<dest>.+)")
_AT_RE = re.compile(r"(?:我在|起点(?:是|在)?)(?P<origin>.+)")
# 纯意图、没有地点：不要把整句当成起点去搜 POI。
_TRIGGER_ONLY_RE = re.compile(
    r"^(我要|帮我|请)?(打个车|打车|叫个车|叫车|出发)[吧呀啊呢！!。.~～]*$"
)
_HERE_WORDS = frozenset({"当前位置", "我的位置", "我在这儿", "我在这里", "这里", "这儿"})
# 演示没有真实定位；用户说「当前位置」落到种子点望京SOHO。
_DEMO_HERE_POI_NAME = "望京SOHO"

_VEHICLE_MAP = {
    "快车": "express",
    "专车": "premier",
    "特惠": "discount",
    "express": "express",
    "premier": "premier",
    "discount": "discount",
}


def _passenger_no() -> int | None:
    """演示乘客号。与商品/申诉共用 LIMBS_TEST_DRIVER_NO，避免再向用户要编号。"""
    raw = (os.getenv("LIMBS_TEST_DRIVER_NO") or "").strip()
    if raw.isdigit():
        logger.info("[打车] 乘客号来自环境变量 | passengerNo=%s", raw)
        return int(raw)
    try:
        from app.core.config import settings

        cfg = (getattr(settings, "limbs_test_driver_no", None) or "").strip()
        if cfg.isdigit():
            logger.info("[打车] 乘客号来自配置 | passengerNo=%s", cfg)
            return int(cfg)
    except Exception as exc:  # noqa: BLE001
        logger.warning("[打车] 读取乘客号配置失败: %s", exc)
        return None
    logger.warning("[打车] 未配置演示乘客号，本轮不能叫车")
    return None


def _clip(text: Any, n: int = 240) -> str:
    """日志截断，避免把整段 MCP JSON 打爆。"""
    raw = "" if text is None else str(text)
    return raw if len(raw) <= n else raw[:n] + "…"


def _slot_view(pending: dict[str, Any]) -> dict[str, Any]:
    """给日志用的槽位摘要，不含候选大列表细节以外的噪声。"""
    keys = (
        "stage",
        "quote_only",
        "origin_text",
        "dest_text",
        "origin_poi_id",
        "dest_poi_id",
        "origin_name",
        "dest_name",
        "poi_role",
        "estimate_token",
        "vehicle_type",
        "order_id",
        "passenger_no",
    )
    view = {k: pending.get(k) for k in keys if pending.get(k) not in (None, "")}
    cands = pending.get("poi_candidates") or []
    if cands:
        view["poi_candidates"] = [c.get("name") for c in cands if isinstance(c, dict)]
    return view


def _parse_json(raw: str) -> dict[str, Any]:
    """解析 limbs 返回。MCP 有时会在 JSON 外包一层说明文字，所以再兜底截取花括号。"""
    text = (raw or "").strip()
    if not text:
        logger.warning("[打车] MCP 返回空字符串")
        return {}
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        start = text.find("{")
        end = text.rfind("}")
        if start < 0 or end <= start:
            logger.warning("[打车] MCP 返回不是 JSON | raw=%s", _clip(text))
            return {"ok": False, "error": "bad_json", "message": text[:300]}
        try:
            data = json.loads(text[start : end + 1])
        except json.JSONDecodeError:
            logger.warning("[打车] MCP JSON 截取后仍失败 | raw=%s", _clip(text))
            return {"ok": False, "error": "bad_json", "message": text[:300]}
    return data if isinstance(data, dict) else {"ok": False, "error": "bad_json"}


def _json_out(data: dict[str, Any]) -> str:
    return json.dumps(data, ensure_ascii=False)


def _pending(session_id: str) -> dict[str, Any]:
    """取或创建本会话 pending。空 session 返回临时 dict，不入库。"""
    sid = (session_id or "").strip()
    if not sid:
        logger.warning("[打车] pending 缺少 session_id，本轮状态不会保留")
        return {"stage": "", "quote_only": False}
    if sid not in _PENDING:
        _PENDING[sid] = {"stage": "", "quote_only": False}
        logger.info("[打车] 新建会话状态 | sid=%s", sid)
    return _PENDING[sid]


def _set_stage(pending: dict[str, Any], stage: str, *, sid: str, reason: str) -> None:
    """切换阶段并打一行，方便对照「卡在哪一步」。"""
    old = pending.get("stage") or ""
    pending["stage"] = stage
    if old != stage:
        logger.info(
            "[打车] 阶段切换 | sid=%s | %s → %s | reason=%s | slots=%s",
            sid,
            old or "(empty)",
            stage,
            reason,
            _slot_view(pending),
        )


def ride_owns_session(session_id: str) -> bool:
    """打车流程未结束时，路由应锁在打车竖线，避免「取消订单」被退款抢走。"""
    stage = (_PENDING.get(session_id) or {}).get("stage")
    owned = bool(stage) and stage not in {"", "done", "cancelled"}
    if owned:
        logger.info("[打车] 会话仍被占用 | sid=%s | stage=%s", session_id, stage)
    return owned


def clear_pending_ride(session_id: str) -> None:
    """意图转移或流程结束时清槽位和卡片缓存。"""
    if not session_id:
        return
    had = session_id in _PENDING or session_id in _OPTIONS
    _PENDING.pop(session_id, None)
    _OPTIONS.pop(session_id, None)
    if had:
        logger.info("[打车] 已清理 pending | sid=%s", session_id)


def consume_ride_options_for_emit(session_id: str) -> list[dict[str, Any]]:
    """SSE 收尾取走本轮卡片。取走即清空。"""
    opts = _OPTIONS.pop(session_id, None) or []
    if opts:
        logger.info(
            "[打车] 取出卡片 | sid=%s | n=%s | kinds=%s",
            session_id,
            len(opts),
            [o.get("kind") for o in opts],
        )
    return list(opts)


def peek_ride_options(session_id: str) -> list[dict[str, Any]]:
    return list(_OPTIONS.get(session_id) or [])


def _emit(session_id: str, options: list[dict[str, Any]]) -> None:
    """写入本轮卡片缓存。空列表也覆盖，表示这轮不要旧卡。"""
    if not session_id:
        return
    _OPTIONS[session_id] = list(options)
    logger.info(
        "[打车] 写入卡片缓存 | sid=%s | n=%s | kinds=%s",
        session_id,
        len(options),
        [o.get("kind") for o in options],
    )


def _reply(data: dict[str, Any]) -> dict[str, Any]:
    """状态机统一出口：answer 是给模型/旁路看的 JSON 事实。"""
    logger.info(
        "[打车] 本步结果 | status=%s | hint=%s | order=%s",
        data.get("status"),
        _clip(data.get("hint"), 80),
        data.get("order_id") or "",
    )
    return {"answer": _json_out(data)}


def _hint_result(status: str, hint: str, **extra: Any) -> dict[str, Any]:
    out = {"status": status, "hint": hint}
    out.update(extra)
    return _reply(out)


def ride_flow_hint(session_id: str) -> str | None:
    """注入 system：提醒模型按当前 stage 调 rideHail，不要空口推进。"""
    pending = _PENDING.get(session_id) or {}
    stage = pending.get("stage")
    if not stage or stage in {"done", "cancelled"}:
        return None
    mapping = {
        "need_passenger": "打车流程：服务端暂未配置演示乘客号，不要向用户索要编号。",
        "need_origin": "打车流程：还缺起点。调用 rideHail(action=start) 并带上用户原话，不要自己编地点。",
        "need_destination": "打车流程：还缺终点。调用 rideHail(action=start) 并带上用户原话。",
        "need_poi_confirm": "打车流程：地点有多个候选。等用户点卡或说出完整店名，再 rideHail(action=select_poi)。",
        "estimated": "打车流程：已预估，等用户确认。只许 rideHail(action=confirm) 或 cancel；只询价则不要 confirm。",
        "in_trip": "打车流程：已下单。查进度必须 rideHail(action=query)，以查单结果为准。",
        "confirm_cancel": "打车流程：取消需确认取消费。只许 rideHail(action=cancel_confirm) 或继续 query。",
    }
    hint = mapping.get(str(stage))
    if hint:
        logger.info("[打车] 流程提示 | sid=%s | stage=%s", session_id, stage)
    return hint


def _clean_place(text: str) -> str:
    """去掉句末语气词和询价尾巴，得到可搜的地点短语。

    「到国贸多少钱」里的终点应是「国贸」，不能把「多少钱」拿去搜 POI。
    """
    value = (text or "").strip()
    value = re.sub(r"[。！？!?，,]+$", "", value)
    value = re.sub(r"(吧|呀|啊|呢)$", "", value)
    # 询价尾巴和改写套话都剥掉：「国贸多少钱」「国贸的打车费用」都应收成「国贸」
    value = re.sub(r"(的)?(打车|叫车)?(预估)?(费用|价格|多少钱)$", "", value)
    value = re.sub(r"(的)?(打车|叫车)$", "", value)
    value = re.sub(r"[。！？!?，,]+$", "", value)
    cleaned = value.strip()
    if cleaned != (text or "").strip():
        logger.info("[打车] 地点清洗 | raw=%r | cleaned=%r", (text or "").strip(), cleaned)
    return cleaned


def _normalize_here(pending: dict[str, Any]) -> None:
    """「当前位置」没有真实 GPS，统一映射到演示起点望京SOHO。"""
    origin = str(pending.get("origin_text") or "").strip()
    if origin in _HERE_WORDS:
        logger.info("[打车] 当前位置映射演示起点 | from=%s | to=%s", origin, _DEMO_HERE_POI_NAME)
        pending["origin_text"] = _DEMO_HERE_POI_NAME
        pending["origin_from_here"] = True


def _extract_slots(text: str, pending: dict[str, Any], *, sid: str) -> None:
    """从用户原话抽起点/终点/询价标记。只补空槽，已确认的 poi 不在这里改写。

    抽槽顺序：
      1. 询价词 → quote_only
      2. 「当前位置」且还没有起点 → 望京SOHO
      3. 「从 A 到/去 B」一次填两端
      4. 「我在 A」补起点
      5. 「打车去/去 B」补终点
      6. 若正在追问起点或终点，且本句不是纯意图，整句当作地点
    """
    raw = (text or "").strip()
    before = _slot_view(pending)
    if not raw:
        logger.info("[打车] 抽槽跳过：空文本 | sid=%s", sid)
        return
    if _QUOTE_RE.search(raw) and not re.search(r"叫车|下单|确认", raw):
        pending["quote_only"] = True
        logger.info("[打车] 识别为询价，不主动下单 | sid=%s | text=%r", sid, raw[:60])
    if _HERE_RE.search(raw) and not pending.get("origin_text"):
        pending["origin_text"] = _DEMO_HERE_POI_NAME
        pending["origin_from_here"] = True
        logger.info("[打车] 用户说当前位置 | sid=%s | origin=%s", sid, _DEMO_HERE_POI_NAME)
    matched = _FROM_TO_RE.search(raw)
    if matched:
        pending["origin_text"] = _clean_place(matched.group("origin"))
        pending["dest_text"] = _clean_place(matched.group("dest"))
        _normalize_here(pending)
        logger.info("[打车] 抽槽 从A到B | sid=%s | 前=%s | 后=%s", sid, before, _slot_view(pending))
        return
    at = _AT_RE.search(raw)
    if at and not pending.get("origin_poi_id"):
        pending["origin_text"] = _clean_place(at.group("origin"))
    go = _GO_RE.search(raw)
    if go and not pending.get("dest_poi_id"):
        pending["dest_text"] = _clean_place(go.group("dest"))
        _normalize_here(pending)
        logger.info("[打车] 抽槽 去某地 | sid=%s | 前=%s | 后=%s", sid, before, _slot_view(pending))
        return
    stage = pending.get("stage")
    if _TRIGGER_ONLY_RE.fullmatch(raw):
        logger.info("[打车] 纯叫车意图，本句不当地点 | sid=%s | text=%r", sid, raw)
        _normalize_here(pending)
        return
    if stage == "need_origin" and not pending.get("origin_text"):
        pending["origin_text"] = _clean_place(raw)
    elif stage == "need_destination" and not pending.get("dest_text"):
        pending["dest_text"] = _clean_place(raw)
    elif stage == "need_poi_confirm":
        pending["poi_pick_text"] = _clean_place(raw)
    elif stage in {"", "estimated", "done", "cancelled"} and not pending.get("dest_text"):
        # 已预估后用户改口「改去机场」：GO_RE 没命中时，把短句当新终点再搜。
        if stage == "estimated" and raw and not _CONFIRM_RE.search(raw) and not _QUERY_RE.search(raw):
            pending["dest_text"] = _clean_place(raw)
            pending.pop("dest_poi_id", None)
            pending.pop("dest_name", None)
            logger.info("[打车] 预估后改终点文本 | sid=%s | dest_text=%s", sid, pending.get("dest_text"))
    _normalize_here(pending)
    logger.info("[打车] 抽槽结束 | sid=%s | 前=%s | 后=%s", sid, before, _slot_view(pending))


def _vehicle_from_text(text: str) -> str:
    """口语车型 → reality 编码。未点名则返回空，confirm 时再落到推荐车型。"""
    raw = text or ""
    for key, code in _VEHICLE_MAP.items():
        if key in raw:
            logger.info("[打车] 口语命中车型 | text含=%s | code=%s", key, code)
            return code
    return ""


def _call_ride_mcp(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """打车内部 MCP 调用：入参、出参都打日志，再解析成 dict。"""
    logger.info("[打车] MCP → | tool=%s | args=%s", name, arguments)
    raw = _call_limbs(name, arguments)
    logger.info("[打车] MCP ← | tool=%s | raw=%s", name, _clip(raw, 500))
    return _parse_json(raw)


def _search_poi(keyword: str) -> list[dict[str, Any]]:
    """按关键词搜演示 POI。万达这类别名会返回多家店。"""
    data = _call_ride_mcp("searchRidePoi", {"keyword": keyword})
    pois = data.get("pois") if isinstance(data, dict) else None
    if not isinstance(pois, list):
        logger.warning("[打车] 搜点无 pois 列表 | keyword=%s | data=%s", keyword, _clip(data))
        return []
    out = [p for p in pois if isinstance(p, dict) and p.get("poiId")]
    logger.info(
        "[打车] 搜点结果 | keyword=%s | n=%s | names=%s",
        keyword,
        len(out),
        [p.get("name") for p in out],
    )
    return out


def _bind_poi(pending: dict[str, Any], role: str, poi: dict[str, Any], *, sid: str) -> None:
    """把搜到的唯一地点写入对应端槽位。role=origin|dest。"""
    pending[f"{role}_poi_id"] = poi.get("poiId")
    pending[f"{role}_name"] = poi.get("name")
    pending[f"{role}_text"] = poi.get("name")
    logger.info(
        "[打车] 绑定地点 | sid=%s | role=%s | poiId=%s | name=%s",
        sid,
        role,
        poi.get("poiId"),
        poi.get("name"),
    )


def _resolve_role(pending: dict[str, Any], role: str, *, sid: str) -> dict[str, Any] | None:
    """解析一端地点。

    返回 None 表示这一端已经落到唯一 poi_id，调用方继续下一项。
    返回 dict 表示还要追问、搜不到、或需要用户从候选里点选。
    """
    if pending.get(f"{role}_poi_id"):
        logger.info("[打车] 地点已绑定，跳过搜索 | sid=%s | role=%s | poi=%s", sid, role, pending.get(f"{role}_poi_id"))
        return None
    text = str(pending.get(f"{role}_text") or "").strip()
    if not text:
        stage = "need_origin" if role == "origin" else "need_destination"
        _set_stage(pending, stage, sid=sid, reason=f"缺少{role}")
        ask = "请问从哪里出发？" if role == "origin" else "已记下起点，请问要去哪里？"
        logger.info("[打车] 追问地点 | sid=%s | role=%s | ask=%s", sid, role, ask)
        return {
            "status": pending["stage"],
            "hint": ask,
            "origin": pending.get("origin_name") or pending.get("origin_text"),
        }
    pois = _search_poi(text)
    if not pois:
        stage = "need_origin" if role == "origin" else "need_destination"
        _set_stage(pending, stage, sid=sid, reason="poi_not_found")
        pending.pop(f"{role}_text", None)
        logger.info("[打车] 地点未命中 | sid=%s | role=%s | text=%s", sid, role, text)
        return {
            "status": "poi_not_found",
            "hint": f"没有找到「{text}」，请换一个更具体的地点。",
            "role": role,
        }
    exact = [p for p in pois if str(p.get("name") or "") == text]
    # 只有一条，或名称完全相等且唯一，才直接绑定；「万达」必须让用户选店。
    if len(pois) == 1 or len(exact) == 1:
        _bind_poi(pending, role, exact[0] if exact else pois[0], sid=sid)
        return None
    _set_stage(pending, "need_poi_confirm", sid=sid, reason=f"{role} 多候选")
    pending["poi_role"] = role
    pending["poi_candidates"] = pois
    logger.info(
        "[打车] 地点有歧义 | sid=%s | role=%s | keyword=%s | n=%s",
        sid,
        role,
        text,
        len(pois),
    )
    return {
        "status": "need_poi_confirm",
        "hint": "找到多个地点，请点选其中一个。",
        "role": role,
        "candidates": [
            {"poiId": p.get("poiId"), "name": p.get("name"), "district": p.get("district")}
            for p in pois
        ],
    }


def _poi_cards(pending: dict[str, Any]) -> list[dict[str, Any]]:
    """地点歧义卡。poiId 同时塞进 orderId，兼容只认 orderId 的旧点击字段。"""
    cards = []
    for poi in pending.get("poi_candidates") or []:
        cards.append(
            {
                "kind": "ride_poi",
                "poiId": poi.get("poiId"),
                "orderId": poi.get("poiId"),
                "title": poi.get("name"),
                "subtitle": poi.get("district") or "",
            }
        )
    return cards


def _vehicle_cards(pending: dict[str, Any]) -> list[dict[str, Any]]:
    """车型价卡。非询价时再追加一张确认叫车卡。"""
    cards = []
    for item in pending.get("vehicles") or []:
        cards.append(
            {
                "kind": "ride_vehicle",
                "vehicleType": item.get("vehicleType"),
                "skuId": item.get("vehicleType"),
                "orderId": item.get("vehicleType"),
                "title": item.get("name"),
                "subtitle": f"{pending.get('origin_name')} → {pending.get('dest_name')}",
                "paid": item.get("price"),
            }
        )
    if not pending.get("quote_only"):
        cards.append(
            {
                "kind": "ride_confirm",
                "orderId": pending.get("estimate_token") or "confirm",
                "title": "确认叫车",
                "subtitle": "按当前推荐车型下单",
                "vehicleType": (pending.get("vehicles") or [{}])[0].get("vehicleType"),
            }
        )
    logger.info(
        "[打车] 组装车型卡 | quote_only=%s | vehicles=%s | confirm_card=%s",
        pending.get("quote_only"),
        len(pending.get("vehicles") or []),
        not pending.get("quote_only"),
    )
    return cards


def _status_card(data: dict[str, Any]) -> list[dict[str, Any]]:
    """行程状态只读卡。前端不可点，避免把查单当成再次下单。"""
    return [
        {
            "kind": "ride_status",
            "orderId": data.get("orderId") or data.get("order_id"),
            "title": data.get("statusText") or data.get("status_text") or data.get("status"),
            "subtitle": f"{data.get('originName') or ''} → {data.get('destName') or ''}".strip(" →"),
            "paid": data.get("price"),
        }
    ]


def _invalidate_estimate(pending: dict[str, Any], *, sid: str, reason: str) -> None:
    """起终点变化后旧 token 不能再用，必须重新 estimateRide。"""
    if pending.get("estimate_token") or pending.get("vehicles"):
        logger.info(
            "[打车] 作废旧预估 | sid=%s | reason=%s | token=%s",
            sid,
            reason,
            pending.get("estimate_token"),
        )
    pending.pop("estimate_token", None)
    pending.pop("vehicles", None)
    pending.pop("vehicle_type", None)


def _estimate(session_id: str, pending: dict[str, Any]) -> dict[str, Any]:
    """两端 poi 齐了才调 reality 预估，写入 10 分钟有效的 estimate_token。"""
    passenger = pending.get("passenger_no") or _passenger_no()
    logger.info(
        "[打车] 开始预估 | sid=%s | passenger=%s | origin=%s | dest=%s",
        session_id,
        passenger,
        pending.get("origin_poi_id"),
        pending.get("dest_poi_id"),
    )
    data = _call_ride_mcp(
        "estimateRide",
        {
            "passengerNo": passenger,
            "originPoiId": pending.get("origin_poi_id"),
            "destPoiId": pending.get("dest_poi_id"),
        },
    )
    if not data.get("ok"):
        _set_stage(pending, "need_destination", sid=session_id, reason="estimate_failed")
        logger.warning(
            "[打车] 预估失败 | sid=%s | error=%s | message=%s",
            session_id,
            data.get("error"),
            data.get("message") or data.get("hint"),
        )
        return {
            "status": "error",
            "error": data.get("error") or "estimate_failed",
            "hint": data.get("hint") or data.get("message") or "预估失败，请稍后重试。",
        }
    _set_stage(pending, "estimated", sid=session_id, reason="estimate_ok")
    pending["estimate_token"] = data.get("estimateToken")
    pending["vehicles"] = data.get("vehicles") or []
    pending["origin_name"] = data.get("originName") or pending.get("origin_name")
    pending["dest_name"] = data.get("destName") or pending.get("dest_name")
    _emit(session_id, _vehicle_cards(pending))
    hint = (
        "这是预估价格，需要的话再告诉我叫车。"
        if pending.get("quote_only")
        else "请选择车型并确认叫车。"
    )
    logger.info(
        "[打车] 预估成功 | sid=%s | token=%s | vehicles=%s | quote_only=%s",
        session_id,
        pending.get("estimate_token"),
        [
            f"{v.get('name')}:{v.get('price')}"
            for v in (pending.get("vehicles") or [])
            if isinstance(v, dict)
        ],
        pending.get("quote_only"),
    )
    return {
        "status": "estimated",
        "quote_only": bool(pending.get("quote_only")),
        "estimate_token": pending.get("estimate_token"),
        "origin": pending.get("origin_name"),
        "destination": pending.get("dest_name"),
        "vehicles": pending.get("vehicles"),
        "hint": hint,
    }


def _advance_after_slots(session_id: str, pending: dict[str, Any]) -> dict[str, Any]:
    """槽位推进主循环：先起点、再终点，两端都落到 poi 后立刻预估。"""
    logger.info("[打车] 推进槽位 | sid=%s | slots=%s", session_id, _slot_view(pending))
    missing_origin = _resolve_role(pending, "origin", sid=session_id)
    if missing_origin:
        if missing_origin.get("status") == "need_poi_confirm":
            _emit(session_id, _poi_cards(pending))
        return missing_origin
    missing_dest = _resolve_role(pending, "dest", sid=session_id)
    if missing_dest:
        if missing_dest.get("status") == "need_poi_confirm":
            _emit(session_id, _poi_cards(pending))
        return missing_dest
    return _estimate(session_id, pending)


def _query(pending: dict[str, Any], session_id: str) -> dict[str, Any]:
    """查单。有 order_id 按单查；没有则查该乘客当前进行中订单。状态以 reality 为准。"""
    passenger = pending.get("passenger_no") or _passenger_no()
    order_id = pending.get("order_id") or ""
    logger.info("[打车] 查单 | sid=%s | passenger=%s | order_id=%s", session_id, passenger, order_id or "(active)")
    data = _call_ride_mcp("queryRideOrder", {"passengerNo": passenger, "orderId": order_id})
    if not data.get("ok"):
        logger.warning(
            "[打车] 查单失败 | sid=%s | error=%s | message=%s",
            session_id,
            data.get("error"),
            data.get("message"),
        )
        return {
            "status": "error",
            "error": data.get("error") or "query_failed",
            "hint": data.get("message") or "暂时查不到行程，请稍后重试。",
        }
    status = str(data.get("status") or "")
    if status in {"completed", "cancelled", "none"}:
        _set_stage(
            pending,
            "done" if status != "cancelled" else "cancelled",
            sid=session_id,
            reason=f"query:{status}",
        )
    else:
        _set_stage(pending, "in_trip", sid=session_id, reason=f"query:{status}")
        pending["order_id"] = data.get("orderId") or order_id
    _emit(session_id, _status_card(data) if data.get("orderId") else [])
    logger.info(
        "[打车] 查单结果 | sid=%s | order=%s | status=%s | driver=%s | plate=%s | eta=%s",
        session_id,
        data.get("orderId"),
        status,
        data.get("driverName"),
        data.get("carPlate"),
        data.get("etaMinutes"),
    )
    return {
        "status": status or "unknown",
        "status_text": data.get("statusText"),
        "order_id": data.get("orderId"),
        "origin": data.get("originName"),
        "destination": data.get("destName"),
        "vehicle": data.get("vehicleName"),
        "price": data.get("price"),
        "driver_name": data.get("driverName"),
        "driver_phone": data.get("driverPhone"),
        "car_plate": data.get("carPlate"),
        "eta_minutes": data.get("etaMinutes"),
        "hint": data.get("statusText") or data.get("hint"),
    }


def _confirm(session_id: str, pending: dict[str, Any], vehicle_type: str, text: str) -> dict[str, Any]:
    """用户确认后才 createRideOrder。没有有效预估一律拒绝，防止跳步下单。"""
    if pending.get("stage") != "estimated" or not pending.get("estimate_token"):
        logger.warning(
            "[打车] 拒绝下单：没有有效预估 | sid=%s | stage=%s | token=%s",
            session_id,
            pending.get("stage"),
            pending.get("estimate_token"),
        )
        return {"status": "error", "error": "illegal_action", "hint": "还没有有效预估，不能下单。"}
    if pending.get("quote_only") and not (_CONFIRM_RE.search(text or "") or vehicle_type):
        logger.info("[打车] 询价后未确认，继续停在预估 | sid=%s", session_id)
        return {
            "status": "estimated",
            "quote_only": True,
            "hint": "刚才只是询价。如果要叫车，请确认车型后再下单。",
            "vehicles": pending.get("vehicles"),
        }
    chosen = vehicle_type or _vehicle_from_text(text) or pending.get("vehicle_type") or ""
    if not chosen:
        vehicles = pending.get("vehicles") or []
        chosen = str((vehicles[0] or {}).get("vehicleType") or "") if vehicles else ""
        logger.info("[打车] 未点名车型，使用推荐 | sid=%s | vehicle=%s", session_id, chosen)
    passenger = pending.get("passenger_no") or _passenger_no()
    logger.info(
        "[打车] 确认下单 | sid=%s | passenger=%s | token=%s | vehicle=%s",
        session_id,
        passenger,
        pending.get("estimate_token"),
        chosen,
    )
    data = _call_ride_mcp(
        "createRideOrder",
        {
            "passengerNo": passenger,
            "estimateToken": pending.get("estimate_token"),
            "vehicleType": chosen,
        },
    )
    if not data.get("ok"):
        err = data.get("error") or "create_failed"
        logger.warning("[打车] 下单失败 | sid=%s | error=%s | hint=%s", session_id, err, data.get("hint") or data.get("message"))
        if err == "estimate_expired":
            # token 过期：清掉旧凭证，按原起终点重新预估，让用户再确认一次。
            _invalidate_estimate(pending, sid=session_id, reason="estimate_expired")
            logger.info("[打车] 预估过期，自动重估 | sid=%s", session_id)
            return _estimate(session_id, pending)
        return {
            "status": "error",
            "error": err,
            "hint": data.get("hint") or data.get("message") or "下单未成功。",
        }
    _set_stage(pending, "in_trip", sid=session_id, reason="order_created")
    pending["order_id"] = data.get("orderId")
    pending["vehicle_type"] = data.get("vehicleType")
    pending["quote_only"] = False
    logger.info("[打车] 下单成功，立刻查单校准状态 | sid=%s | order=%s", session_id, pending.get("order_id"))
    queried = _query(pending, session_id)
    queried["status"] = "ordered"
    queried["hint"] = "已为你叫车，正在匹配司机。"
    return queried


def _cancel(session_id: str, pending: dict[str, Any], *, confirm: bool) -> dict[str, Any]:
    """取消。尚未下单只清对话状态；已下单则问 reality。接单后可能要求确认取消费。"""
    order_id = pending.get("order_id")
    if not order_id:
        _set_stage(pending, "cancelled", sid=session_id, reason="cancel_before_order")
        _emit(session_id, [])
        logger.info("[打车] 尚未下单，直接取消对话流程 | sid=%s", session_id)
        return {"status": "cancelled", "hint": "已取消本次叫车，尚未下单。"}
    passenger = pending.get("passenger_no") or _passenger_no()
    logger.info(
        "[打车] 取消订单 | sid=%s | order=%s | confirm=%s | stage=%s",
        session_id,
        order_id,
        confirm,
        pending.get("stage"),
    )
    data = _call_ride_mcp(
        "cancelRideOrder",
        {"passengerNo": passenger, "orderId": order_id, "confirm": confirm},
    )
    if data.get("requiresConfirmation") or data.get("requires_confirmation"):
        _set_stage(pending, "confirm_cancel", sid=session_id, reason="cancel_fee")
        _emit(
            session_id,
            [
                {
                    "kind": "ride_cancel",
                    "orderId": order_id,
                    "title": "确认取消",
                    "subtitle": data.get("hint") or "司机已接单，取消将收取费用",
                    "paid": data.get("cancelFee"),
                }
            ],
        )
        logger.info("[打车] 取消需二次确认 | sid=%s | fee=%s", session_id, data.get("cancelFee"))
        return {
            "status": "need_confirm_cancel",
            "order_id": order_id,
            "cancel_fee": data.get("cancelFee"),
            "hint": data.get("hint") or "取消将收取费用，请确认。",
        }
    if not data.get("ok"):
        logger.warning(
            "[打车] 取消失败 | sid=%s | error=%s | hint=%s",
            session_id,
            data.get("error"),
            data.get("hint") or data.get("message"),
        )
        return {
            "status": "error",
            "error": data.get("error") or "cancel_failed",
            "hint": data.get("hint") or data.get("message") or "取消未成功。",
        }
    _set_stage(pending, "cancelled", sid=session_id, reason="cancel_ok")
    _emit(session_id, [])
    logger.info("[打车] 取消成功 | sid=%s | order=%s | fee=%s", session_id, order_id, data.get("cancelFee"))
    return {
        "status": "cancelled",
        "order_id": order_id,
        "cancel_fee": data.get("cancelFee"),
        "hint": "订单已取消。",
    }


def _allowed(stage: str | None) -> frozenset[str]:
    """当前阶段允许的 action。非法跳步直接拒绝，不靠模型自觉。"""
    if stage in (None, "", "done", "cancelled"):
        return frozenset({"start", "query", "cancel"})
    if stage in {"need_passenger", "need_origin", "need_destination"}:
        return frozenset({"start", "cancel"})
    if stage == "need_poi_confirm":
        return frozenset({"start", "select_poi", "cancel"})
    if stage == "estimated":
        return frozenset({"start", "estimate", "confirm", "cancel"})
    if stage == "in_trip":
        return frozenset({"query", "cancel", "start"})
    if stage == "confirm_cancel":
        return frozenset({"cancel_confirm", "query", "cancel"})
    return _ACTIONS


def _refresh_route_if_text_changed(
    pending: dict[str, Any],
    *,
    sid: str,
    prev_origin: str,
    prev_dest: str,
) -> None:
    """用户改了起点或终点文本时，清掉已绑定 poi 和旧预估。"""
    new_origin = str(pending.get("origin_text") or "")
    new_dest = str(pending.get("dest_text") or "")
    if prev_origin and new_origin and new_origin != prev_origin and new_origin != pending.get("origin_name"):
        logger.info("[打车] 起点文本变化 | sid=%s | %s → %s", sid, prev_origin, new_origin)
        pending.pop("origin_poi_id", None)
        pending.pop("origin_name", None)
        _invalidate_estimate(pending, sid=sid, reason="origin_changed")
    if prev_dest and new_dest and new_dest != prev_dest and new_dest != pending.get("dest_name"):
        logger.info("[打车] 终点文本变化 | sid=%s | %s → %s", sid, prev_dest, new_dest)
        pending.pop("dest_poi_id", None)
        pending.pop("dest_name", None)
        _invalidate_estimate(pending, sid=sid, reason="dest_changed")


def run_ride_hail(
    user_request: str,
    *,
    action: str = "start",
    poi_id: str = "",
    vehicle_type: str = "",
    order_id: str = "",
    session_id: str = "",
) -> dict[str, Any]:
    """同步状态机入口。返回 ``{"answer": "<json>"}``，与商品售卖一致。"""
    sid = (session_id or get_current_session_id() or "").strip()
    pending = _pending(sid) if sid else {"stage": "", "quote_only": False}
    original = get_current_ride_user_text()
    # 模型常把改写句塞进 user_request；有本轮原话时优先用原话抽槽
    text = original or (user_request or "").strip()
    if original and (user_request or "").strip() and original != (user_request or "").strip():
        logger.info(
            "[打车] 抽槽改用用户原话 | model_text=%r | original=%r",
            (user_request or "")[:80],
            original[:80],
        )
    act = (action or "start").strip() or "start"
    if act not in _ACTIONS:
        logger.info("[打车] 未知 action，回落 start | raw=%s", act)
        act = "start"

    logger.info(
        "[打车] → action | sid=%s | action=%s | stage=%s | poi=%s | vehicle=%s | order=%s | text=%r",
        sid,
        act,
        pending.get("stage"),
        poi_id,
        vehicle_type,
        order_id,
        text[:80],
    )

    passenger = _passenger_no()
    if passenger is None:
        _set_stage(pending, "need_passenger", sid=sid, reason="no_passenger")
        return _hint_result("need_passenger", "服务暂时无法叫车，请稍后重试。")
    pending["passenger_no"] = passenger
    if order_id:
        pending["order_id"] = order_id
        logger.info("[打车] 写入订单号 | sid=%s | order_id=%s", sid, order_id)

    stage = pending.get("stage") or ""
    if act not in _allowed(stage):
        logger.warning(
            "[打车] 非法动作 | sid=%s | stage=%s | action=%s | allowed=%s",
            sid,
            stage,
            act,
            sorted(_allowed(stage)),
        )
        return _hint_result(
            "error",
            "当前步骤不能做这个操作。",
            error="illegal_action",
            allowed=sorted(_allowed(stage)),
            stage=stage,
        )

    # 新开打车时先问 reality 有没有进行中订单，避免对话丢状态后重复叫车。
    if act == "start" and stage in {"", "done", "cancelled"}:
        logger.info("[打车] 新开流程前检查进行中订单 | sid=%s | passenger=%s", sid, passenger)
        active = _call_ride_mcp("queryRideOrder", {"passengerNo": passenger, "orderId": ""})
        if active.get("ok") and active.get("orderId") and active.get("status") not in {
            "none",
            "completed",
            "cancelled",
        }:
            pending["order_id"] = active.get("orderId")
            _set_stage(pending, "in_trip", sid=sid, reason="found_active_order")
            logger.info(
                "[打车] 发现进行中订单，改为查单 | sid=%s | order=%s | status=%s",
                sid,
                active.get("orderId"),
                active.get("status"),
            )
            return _reply(_query(pending, sid))

    if act in {"start", "estimate"}:
        if _CANCEL_RE.search(text) and stage not in {"", "done", "cancelled"}:
            logger.info("[打车] start 路径识别到取消口语 | sid=%s", sid)
            return _reply(_cancel(sid, pending, confirm=False))
        if stage == "in_trip" or (_QUERY_RE.search(text) and pending.get("order_id")):
            logger.info("[打车] 已有订单，查单优先于重新收槽 | sid=%s", sid)
            return _reply(_query(pending, sid))
        if stage == "estimated" and _CONFIRM_RE.search(text):
            logger.info("[打车] 预估阶段识别到确认口语 | sid=%s", sid)
            return _reply(_confirm(sid, pending, vehicle_type, text))
        prev_origin = str(pending.get("origin_text") or pending.get("origin_name") or "")
        prev_dest = str(pending.get("dest_text") or pending.get("dest_name") or "")
        _extract_slots(text, pending, sid=sid)
        _refresh_route_if_text_changed(pending, sid=sid, prev_origin=prev_origin, prev_dest=prev_dest)
        return _reply(_advance_after_slots(sid, pending))

    if act == "select_poi":
        pick = (poi_id or "").strip()
        candidates = pending.get("poi_candidates") or []
        chosen = next((p for p in candidates if str(p.get("poiId")) == pick), None)
        if chosen is None and text:
            chosen = next((p for p in candidates if text in str(p.get("name") or "")), None)
            if chosen:
                logger.info("[打车] 用文本命中候选地点 | sid=%s | text=%s | poi=%s", sid, text, chosen.get("poiId"))
        if chosen is None:
            logger.info("[打车] 点选未命中候选 | sid=%s | poi=%s | text=%r", sid, pick, text[:40])
            _emit(sid, _poi_cards(pending))
            return _hint_result("need_poi_confirm", "请从候选地点里选一个。", candidates=candidates)
        role = pending.get("poi_role") or "dest"
        _bind_poi(pending, role, chosen, sid=sid)
        pending.pop("poi_candidates", None)
        pending.pop("poi_role", None)
        pending.pop("poi_pick_text", None)
        return _reply(_advance_after_slots(sid, pending))

    if act == "confirm":
        return _reply(_confirm(sid, pending, vehicle_type, text))
    if act == "query":
        return _reply(_query(pending, sid))
    if act == "cancel":
        return _reply(_cancel(sid, pending, confirm=False))
    if act == "cancel_confirm":
        return _reply(_cancel(sid, pending, confirm=True))
    return _reply(_advance_after_slots(sid, pending))


def _user_facing_reply(data: dict[str, Any]) -> str:
    """旁路不经模型，直接把 hint 说给用户。"""
    status = str(data.get("status") or "")
    hint = str(data.get("hint") or "")
    if hint:
        return hint
    if status == "ordered":
        return "已为你叫车，正在匹配司机。"
    if status == "cancelled":
        return "已取消。"
    return "请继续。"


def _bypass_result(sid: str, raw: str, action_line: str) -> dict[str, Any]:
    """把状态机 JSON 收成卡片旁路结构，供 service 直接 SSE 收尾。"""
    data = _parse_json(raw) if isinstance(raw, str) else {}
    result = {
        "answer": _user_facing_reply(data),
        "options": consume_ride_options_for_emit(sid),
        "tool_json": raw if isinstance(raw, str) else _json_out(data),
        "action_line": action_line,
        "status": data.get("status"),
    }
    logger.info(
        "[打车] 旁路收尾 | sid=%s | action_line=%s | status=%s | options=%s | answer=%s",
        sid,
        action_line,
        result["status"],
        len(result["options"]),
        _clip(result["answer"], 80),
    )
    return result


def try_handle_ride_client_event(
    session_id: str,
    message: str,
    client_event: dict[str, Any] | None,
) -> dict[str, Any] | None:
    """前端点了打车卡：不经模型，直接推进状态机。"""
    if not isinstance(client_event, dict):
        return None
    kind = str(client_event.get("kind") or "").strip().lower()
    sid = (session_id or "").strip()
    if not sid or kind not in {"ride_poi", "ride_vehicle", "ride_confirm", "ride_cancel"}:
        return None
    pending = _PENDING.get(sid) or {}
    stage = pending.get("stage")
    text = (message or "").strip()
    logger.info(
        "[打车] 卡片旁路尝试 | sid=%s | kind=%s | stage=%s | event=%s",
        sid,
        kind,
        stage,
        {k: client_event.get(k) for k in ("poiId", "vehicleType", "skuId", "orderId")},
    )
    if kind == "ride_poi" and stage == "need_poi_confirm":
        poi = str(client_event.get("poiId") or client_event.get("orderId") or "").strip()
        raw = run_ride_hail(text, action="select_poi", poi_id=poi, session_id=sid)["answer"]
        return _bypass_result(sid, raw, f"打车地点卡旁路 poi={poi}")
    if kind in {"ride_vehicle", "ride_confirm"} and stage == "estimated":
        vehicle = str(
            client_event.get("vehicleType") or client_event.get("skuId") or pending.get("vehicle_type") or ""
        ).strip()
        raw = run_ride_hail(text or "确认叫车", action="confirm", vehicle_type=vehicle, session_id=sid)["answer"]
        return _bypass_result(sid, raw, f"打车确认旁路 vehicle={vehicle}")
    if kind == "ride_cancel" and stage == "confirm_cancel":
        raw = run_ride_hail(text or "确认取消", action="cancel_confirm", session_id=sid)["answer"]
        return _bypass_result(sid, raw, "打车取消确认旁路")
    logger.info("[打车] 卡片旁路未认领 | sid=%s | kind=%s | stage=%s", sid, kind, stage)
    return None


def try_handle_ride_text(session_id: str, message: str) -> dict[str, Any] | None:
    """流程进行中时，短回复直接推进，避免再让模型猜 action。

    覆盖：补地点、点名候选店、确认叫车、查进度、取消。
    换话题（买卡/申诉等）不在这里吞掉，交给上层路由。
    """
    sid = (session_id or "").strip()
    pending = _PENDING.get(sid) or {}
    stage = pending.get("stage")
    text = (message or "").strip()
    if not sid or not stage or stage in {"done", "cancelled"} or not text:
        return None
    logger.info("[打车] 文本旁路尝试 | sid=%s | stage=%s | text=%r", sid, stage, text[:60])
    if stage in {"need_origin", "need_destination", "need_poi_confirm"}:
        action = "select_poi" if stage == "need_poi_confirm" else "start"
        raw = run_ride_hail(text, action=action, session_id=sid)["answer"]
        return _bypass_result(sid, raw, f"打车文本旁路 {action}")
    if stage == "estimated" and (_CONFIRM_RE.search(text) or _vehicle_from_text(text)):
        raw = run_ride_hail(text, action="confirm", vehicle_type=_vehicle_from_text(text), session_id=sid)["answer"]
        return _bypass_result(sid, raw, "打车确认文本旁路")
    if stage == "estimated" and not _CANCEL_RE.search(text) and not _QUERY_RE.search(text):
        # 预估后改终点：仍由状态机重估，不把改口交给闲聊。
        if _GO_RE.search(text) or _FROM_TO_RE.search(text) or len(text) <= 16:
            raw = run_ride_hail(text, action="start", session_id=sid)["answer"]
            return _bypass_result(sid, raw, "打车改终点文本旁路")
    if stage in {"in_trip", "confirm_cancel"} and _QUERY_RE.search(text):
        raw = run_ride_hail(text, action="query", session_id=sid)["answer"]
        return _bypass_result(sid, raw, "打车查单文本旁路")
    if _CANCEL_RE.search(text):
        action = "cancel_confirm" if stage == "confirm_cancel" and re.search(r"确认|是的|取消吧", text) else "cancel"
        raw = run_ride_hail(text, action=action, session_id=sid)["answer"]
        return _bypass_result(sid, raw, f"打车取消文本旁路 {action}")
    logger.info("[打车] 文本旁路未认领 | sid=%s | stage=%s", sid, stage)
    return None


def _ride_sync(
    user_request: str,
    action: str,
    poi_id: str,
    vehicle_type: str,
    order_id: str,
    session_id: str,
) -> str:
    """给 LangChain 工具用的同步包装。session 以服务端当前会话为准，不信模型自填。"""
    sid = get_current_session_id() or (session_id or "").strip()
    if session_id and sid and session_id != sid:
        logger.warning("[打车] 忽略模型填写的 session_id | forged=%s | real=%s", session_id, sid)
    logger.info("[打车] 工具入口 rideHail | sid=%s | action=%s", sid, action)
    return str(
        run_ride_hail(
            user_request,
            action=action,
            poi_id=poi_id,
            vehicle_type=vehicle_type,
            order_id=order_id,
            session_id=sid,
        )["answer"]
    )


@tool("rideHail")
async def ride_hail(
    user_request: str,
    action: str = "start",
    poi_id: str = "",
    vehicle_type: str = "",
    order_id: str = "",
    session_id: str = "",
) -> str:
    """乘客打车编排。乘客编号由服务端注入，禁止向用户索要。

    action:
    - start：收集起终点，必要时搜点，齐了就预估
    - select_poi：确认候选地点
    - confirm：用户确认后下单
    - query：按订单号查询真实行程状态
    - cancel / cancel_confirm：取消；接单后可能要二次确认
    """
    import asyncio

    return await asyncio.to_thread(
        _ride_sync,
        user_request,
        action,
        poi_id,
        vehicle_type,
        order_id,
        session_id,
    )
