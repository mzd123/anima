"""司机商品售卖编排（文档型手册 + 状态机）。

外层：
  product_purchase  — 加载 brain/skills/product-purchase/SKILL.md
  productPurchase   — 本文件：action 推进 + 打 limbs MCP

流程：超级版 estimateProduct → 选 SKU 下单(applyOrderByCredit) → confirmProductPay(buy) → 成功卡。
"""

from __future__ import annotations

import json
import logging
import os
import re
from typing import Any

from langchain_core.tools import tool

from app.agent.skills import _call_limbs, clear_pending_refund, get_current_session_id

logger = logging.getLogger("brain.product")

_PENDING: dict[str, dict[str, Any]] = {}

_ACTIONS = frozenset({"start", "estimate", "select", "pay", "cancel"})

# 口误：天→甜（「买15甜的吧」）；不绑定具体 SKU，只修文本再对 MCP 目录匹配
_DAY_TYPO_RE = re.compile(r"(?P<n>\d+|三|五|七|十五)\s*甜")

# 中文天数 → cardType；匹配口语与 Dubbo「三天卡/七天卡/十五天卡」
_CN_DAY_TO_TYPE: dict[str, int] = {
    "三": 3,
    "五": 5,
    "七": 7,
    "十五": 15,
}
_TYPE_TO_CN: dict[int, str] = {3: "三", 5: "五", 7: "七", 15: "十五"}


def _normalize_user_text(text: str) -> str:
    """纠正常见口误后再做目录匹配。"""
    raw = (text or "").strip()
    if not raw:
        return ""
    return _DAY_TYPO_RE.sub(lambda m: f"{m.group('n')}天", raw)


def _card_type_days(item: dict[str, Any]) -> int | None:
    """从 SKU 的 cardType 或名称里抽出天数。"""
    if not isinstance(item, dict):
        return None
    raw = item.get("cardType")
    if raw is not None and str(raw).strip() != "":
        try:
            n = int(raw)
            if n > 0:
                return n
        except (TypeError, ValueError):
            pass
    name = str(item.get("name") or "")
    m = re.search(r"(\d+)\s*天", name)
    if m:
        return int(m.group(1))
    for cn, days in sorted(_CN_DAY_TO_TYPE.items(), key=lambda x: -len(x[0])):
        if f"{cn}天" in name:
            return days
    return None


def _days_mentioned_in_text(
    text: str, *, catalog: list[dict[str, Any]] | None = None
) -> list[int]:
    """用户话里点到的天数（阿拉伯/中文）；长词优先，避免「五」误伤「十五」。

    纯数字「7」不写死套餐表：仅当本轮目录里真有对应 cardType 才算点到。
    """
    raw = _normalize_user_text(text)
    if not raw:
        return []
    found: list[int] = []
    for m in re.finditer(r"(?<!\d)(\d+)\s*天", raw):
        found.append(int(m.group(1)))
    # 十五天 / 七天卡 / 三天的
    for cn, days in sorted(_CN_DAY_TO_TYPE.items(), key=lambda x: -len(x[0])):
        if re.search(rf"{cn}\s*天", raw):
            found.append(days)
    # 纯数字：只对目录里出现的天数生效（目录变了不用改代码）
    if re.fullmatch(r"\d{1,2}", raw) and catalog:
        n = int(raw)
        if any(_card_type_days(it) == n for it in catalog):
            found.append(n)
    # 去重保序
    return list(dict.fromkeys(found))


def _catalog_choice_labels(catalog: list[dict[str, Any]]) -> list[str]:
    """给人看的可选商品短名，用于选错引导。"""
    labels: list[str] = []
    for it in catalog:
        if not isinstance(it, dict):
            continue
        days = _card_type_days(it)
        name = str(it.get("name") or it.get("skuId") or "").strip()
        if days:
            labels.append(f"{days}天卡")
        elif name:
            labels.append(name)
    return list(dict.fromkeys(labels))


def _sku_match_guide(catalog: list[dict[str, Any]]) -> str:
    labels = _catalog_choice_labels(catalog)
    if not labels:
        return "请先预估商品；点选卡片，或直接说「3天卡 / 7天卡 / 15天卡」。"
    joined = "、".join(labels)
    return (
        f"当前可售：{joined}。"
        "请点下方商品卡，或按天数描述（例：「要15天的」「七天卡」）；"
        "不要说不在列表里的天数或其它商品名。"
    )


def _sku_id_key(raw: str) -> str:
    """去掉分隔符后的 id 指纹，用于把 SUPER_15 / SUPER-15 对上 MCP 的 SUPER-15D。"""
    return re.sub(r"[^A-Z0-9]", "", (raw or "").strip().upper())


def _match_sku_id_in_catalog(raw: str, catalog: list[dict[str, Any]]) -> str | None:
    """把模型/点卡传来的 sku 字符串收敛到本轮 MCP 目录里的真实 skuId。"""
    key = _sku_id_key(raw)
    if not key or len(key) < 3:
        return None
    exact: list[str] = []
    fuzzy: list[str] = []
    for it in catalog:
        if not isinstance(it, dict):
            continue
        sid = str(it.get("skuId") or "").strip()
        if not sid:
            continue
        ck = _sku_id_key(sid)
        if not ck:
            continue
        if key == ck:
            exact.append(sid)
        elif len(key) >= 4 and len(ck) >= 4 and (key in ck or ck in key):
            fuzzy.append(sid)
    if exact:
        return exact[0]
    if len(fuzzy) == 1:
        return fuzzy[0]
    return None


def _name_needles(name: str, card_type: int | None = None) -> list[str]:
    """从 MCP 商品名 / cardType 抽出可匹配口语的片段（含中文天数）。"""
    name = (name or "").strip()
    out: list[str] = []
    if name:
        out.append(name)
        bare = re.sub(r"[（(][^）)]*[）)]", "", name).strip()
        if bare and bare != name:
            out.append(bare)
        base = bare or name
        if "·" in base:
            short = base.split("·")[-1].strip()
            if len(short) >= 2:
                out.append(short)
    days_list: list[int] = []
    if card_type is not None and card_type > 0:
        days_list.append(card_type)
    for m in re.finditer(r"(\d+)\s*天", name):
        days_list.append(int(m.group(1)))
    for cn, days in _CN_DAY_TO_TYPE.items():
        if f"{cn}天" in name:
            days_list.append(days)
    for days in dict.fromkeys(days_list):
        out.append(f"{days}天卡")
        out.append(f"{days}天")
        cn = _TYPE_TO_CN.get(days)
        if cn:
            out.append(f"{cn}天卡")
            out.append(f"{cn}天")
    seen: set[str] = set()
    uniq: list[str] = []
    for n in sorted(out, key=len, reverse=True):
        if n and n not in seen:
            seen.add(n)
            uniq.append(n)
    return uniq


def _pending_catalog(pending: dict[str, Any] | None) -> list[dict[str, Any]]:
    if not pending:
        return []
    raw = pending.get("skus") or []
    if not isinstance(raw, list):
        return []
    return [x for x in raw if isinstance(x, dict) and x.get("skuId")]


def _driver_no(pending: dict[str, Any] | None = None) -> int | None:
    """
    司机号自动解析（禁止让用户口头提供）。

    优先级：pending.driver_no → 进程环境变量 → Settings(.env)。
    ≈ Java：先 ThreadLocal/会话，再 @Value("${limbs.test.driver-no}")。
    """
    if pending and pending.get("driver_no") is not None:
        try:
            n = int(pending["driver_no"])
            if n > 0:
                return n
        except (TypeError, ValueError):
            pass
    raw = (os.getenv("LIMBS_TEST_DRIVER_NO") or "").strip()
    if raw.isdigit():
        return int(raw)
    try:
        from app.core.config import settings

        cfg = (getattr(settings, "limbs_test_driver_no", None) or "").strip()
        if cfg.isdigit():
            return int(cfg)
    except Exception:  # noqa: BLE001
        pass
    return None


def _estimate_payload(pending: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """拼 estimateProduct 入参；缺司机号返回 None。"""
    driver_no = _driver_no(pending)
    if driver_no is None:
        return None
    return {"spuType": "super", "driverNo": driver_no}


def _skus_from_estimate(raw: str) -> list[dict[str, Any]]:
    """Dubbo 包装 {ok, skus:[...]}；亦兼容纯数组。"""
    items = _parse_json(raw)
    if isinstance(items, dict):
        if items.get("ok") is False:
            return []
        nested = items.get("skus")
        items = nested if isinstance(nested, list) else []
    if not isinstance(items, list):
        return []
    return [x for x in items if isinstance(x, dict) and x.get("skuId")]


def _fetch_catalog(pending: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """向 MCP 拉可售 SKU；权威目录只来自这里。"""
    payload = _estimate_payload(pending)
    if payload is None:
        return []
    raw = _call_limbs("estimateProduct", payload)
    return _skus_from_estimate(raw)


def _ensure_catalog(
    pending: dict[str, Any] | None,
    *,
    spu_type: str = "",
    text: str = "",
) -> list[dict[str, Any]]:
    """优先用 pending 里上次预估结果；没有则再打一次 estimateProduct。"""
    catalog = _pending_catalog(pending)
    if catalog:
        return catalog
    # 支付/结束阶段不应为了选 SKU 再打预估
    if pending and pending.get("stage") in ("confirm_pay", "done", "need_driver_no"):
        return []
    return _fetch_catalog(pending)


def _bind_catalog(
    session_id: str,
    pending: dict[str, Any] | None,
    catalog: list[dict[str, Any]],
) -> dict[str, Any]:
    """把现拉的 MCP 目录写入 pending，避免 estimate→select 短路后丢 skus。

    返回值必须是 `_PENDING[sid]` 本体（有 sid 时），避免后续写到浅拷贝丢失。
    """
    sid = (session_id or "").strip()
    if sid and sid in _PENDING:
        base = _PENDING[sid]
    else:
        base = dict(pending or {})
    if not catalog:
        if sid and sid not in _PENDING:
            _PENDING[sid] = base
        return base
    if not _pending_catalog(base):
        base["skus"] = list(catalog)
        stage = base.get("stage")
        if stage not in ("confirm_pay", "done", "active_vip"):
            base["stage"] = "select_sku"
        if base.get("driver_no") is None:
            dn = _driver_no(base)
            if dn is not None:
                base["driver_no"] = dn
        base.setdefault("spu_type", "super")
    if sid:
        _PENDING[sid] = base
    return base


def consume_product_options_for_emit(session_id: str) -> list[dict[str, Any]]:
    """本轮 estimate/select/pay 写入的卡片；推一次后清 emit 标记。"""
    pending = _PENDING.get(session_id) or {}
    if not pending.get("emit_options"):
        return []
    pending["emit_options"] = False
    options = pending.get("options") or []
    return list(options) if isinstance(options, list) else []


def peek_confirm_pay_options(session_id: str) -> list[dict[str, Any]]:
    """emit 标记丢失时的兜底：confirm_pay 阶段仍有支付卡则原样返回（不改 pending）。"""
    pending = _PENDING.get(session_id) or {}
    if pending.get("stage") != "confirm_pay":
        return []
    opts = pending.get("options") or []
    if not (
        isinstance(opts, list)
        and opts
        and all(isinstance(o, dict) and o.get("kind") == "pay" for o in opts)
    ):
        return []
    return list(opts)


def product_owns_session(session_id: str) -> bool:
    """售卖状态机未结束时占用会话（与退款互斥）。"""
    if not session_id:
        return False
    stage = (_PENDING.get(session_id) or {}).get("stage")
    return bool(stage) and stage != "done"


def clear_pending_product(session_id: str) -> None:
    """清掉买卡 pending（报修流程启动时互斥调用）。"""
    if session_id:
        _PENDING.pop(session_id, None)


def _clear_peer_workplace_pending(session_id: str) -> None:
    """买卡推进时清掉同会话报修 sticky pending。"""
    if not session_id:
        return
    try:
        from app.agent.workplace_skill import clear_pending_workplace

        clear_pending_workplace(session_id)
    except Exception:  # noqa: BLE001
        pass


def _allowed_actions(stage: str | None) -> frozenset[str]:
    """按 pending.stage 允许的 action；非法调用由状态机硬拒。"""
    if stage in (None, "", "done"):
        return frozenset({"start", "estimate", "select", "cancel"})
    if stage == "need_driver_no":
        return frozenset({"start", "estimate", "cancel"})
    if stage == "active_vip":
        # 已有生效卡：只许再查一次 home 或取消，禁止下单/支付
        return frozenset({"start", "estimate", "cancel"})
    if stage == "select_sku":
        # estimate/start：刷新列表或显式 SKU 短路；禁止 pay
        return frozenset({"select", "estimate", "start", "cancel"})
    if stage == "confirm_pay":
        return frozenset({"pay", "cancel"})
    return frozenset({"start", "estimate", "select", "pay", "cancel"})


def product_flow_hint(session_id: str) -> str | None:
    """注入 system：提醒模型按 pending 阶段调 productPurchase。"""
    pending = _PENDING.get(session_id) or {}
    if not pending:
        return None
    stage = pending.get("stage")
    if stage == "need_driver_no":
        return (
            "# 商品售卖进行中：服务端暂未配置试调司机号，无法预估。"
            "不要向用户索要司机编号或环境变量名；说明稍后再试或联系运维；禁止 select/pay。"
        )
    if stage == "active_vip":
        vip = pending.get("active_vip") or {}
        label = vip.get("cardTypeLabel") or (
            f"{vip.get('cardType')}天卡" if vip.get("cardType") else "超级版"
        )
        return (
            "# 商品售卖：司机已有生效中超级版，禁止再预估售卖。"
            f"向用户描述当前卡（{label}）即可；可 start/estimate 再查，或 cancel。"
            "禁止 select/pay。"
        )
    if stage == "select_sku":
        labels = _catalog_choice_labels(_pending_catalog(pending))
        label_hint = "、".join(labels) if labels else "本轮预估返回的天数卡"
        return (
            "# 商品售卖进行中：待选 SKU（前端已出商品卡；点卡走服务端旁路）。"
            f"口语点名 → productPurchase(action=select)，对照可售：{label_hint}。"
            "对不上时工具会返回 sku_not_matched，按 hint 引导用户改述；"
            "禁止 pay；不要编造 skuId；取消 → cancel。"
        )
    if stage == "confirm_pay":
        oid = pending.get("order_id") or ""
        return (
            "# 商品售卖进行中：待确认支付（点支付卡走服务端旁路）。"
            f"只许 productPurchase(action=pay, order_id={oid}) 或 cancel。"
            "禁止 estimate/select/start；order_id 必须用 pending 订单号。"
        )
    return None


def _user_facing_reply(data: dict[str, Any]) -> str:
    """卡片旁路时不经 LLM，按状态机结果生成对用户话术。"""
    status = str(data.get("status") or "")
    if status == "need_confirm_pay":
        name = data.get("name") or "商品"
        price = data.get("price")
        tail = f"，应付 ¥{price}" if price is not None else ""
        return f"已为你下单「{name}」{tail}。请点击确认支付。"
    if status == "paid":
        name = data.get("name") or "商品"
        return f"「{name}」购买成功。"
    if status == "cancelled":
        return "已取消本次购买。"
    if status == "need_select_sku":
        return "请点选商品卡片继续。"
    if status == "has_active_vip":
        return str(data.get("hint") or "你已有生效中的超级版，无需重复购买。")
    if status == "sku_not_matched":
        return str(data.get("hint") or _sku_match_guide([]))
    if status == "need_driver_no":
        return "服务端暂未就绪司机身份，暂时无法预估超级版；请稍后重试，不要向用户要编号。"
    if status == "error":
        err = data.get("hint") or data.get("message") or data.get("error") or "请重试"
        return f"操作未成功：{err}"
    return data.get("hint") or "请继续。"


def _product_bypass_result(
    sid: str, raw: str, *, action_line: str
) -> dict[str, Any]:
    data = _parse_json(raw) if isinstance(raw, str) else None
    if not isinstance(data, dict):
        data = {"status": "error", "error": "bad_bypass_payload"}
    options = consume_product_options_for_emit(sid)
    # 兜底：已下单待支付但 emit 标记丢了，仍推支付卡，避免「请点下方支付卡」却空白
    if not options:
        options = peek_confirm_pay_options(sid)
        if options:
            logger.warning(
                "[商品] emit_options 丢失，兜底重推支付卡 | sid=%s | n=%s",
                sid,
                len(options),
            )
    logger.info(
        "[商品] 旁路完成 | %s | status=%s | options=%s",
        action_line,
        data.get("status"),
        len(options),
    )
    return {
        "answer": _user_facing_reply(data),
        "options": options,
        "tool_json": raw if isinstance(raw, str) else _json_out(data),
        "action_line": action_line,
        "status": data.get("status"),
    }


def try_handle_product_client_event(
    session_id: str,
    message: str,
    client_event: dict[str, Any] | None,
) -> dict[str, Any] | None:
    """商品/支付卡点击旁路：命中则推进状态机并返回 answer/options；否则 None 走 LLM。"""
    if not isinstance(client_event, dict):
        return None
    kind = str(client_event.get("kind") or "").strip().lower()
    sid = (session_id or "").strip()
    if not sid or kind not in {"product", "pay"}:
        return None

    pending = _PENDING.get(sid) or {}
    stage = pending.get("stage")
    text = (message or "").strip()
    logger.info(
        "[商品] 点卡旁路尝试 | kind=%s | stage=%s | message=%r | skuId=%r | orderId=%r",
        kind,
        stage,
        text[:40],
        client_event.get("skuId"),
        client_event.get("orderId"),
    )

    if kind == "product":
        if stage != "select_sku":
            logger.info("[商品] 点卡旁路跳过：阶段不是 select_sku | stage=%s", stage)
            return None
        sku = str(client_event.get("skuId") or "").strip()
        if not sku:
            # 前端偶发只带回天数文案，按目录解析
            sku = _pick_sku("", text, pending) or ""
        if not sku:
            logger.info("[商品] 点卡旁路跳过：无 skuId 且无法从文案解析")
            return None
        raw = run_product_purchase(
            text or sku, action="select", sku_id=sku, session_id=sid
        )["answer"]
        return _product_bypass_result(
            sid, raw, action_line=f"商品卡旁路 select sku_id={sku}"
        )

    if stage != "confirm_pay":
        logger.info("[商品] 支付卡旁路跳过：阶段不是 confirm_pay | stage=%s", stage)
        return None
    oid = str(
        client_event.get("orderId") or pending.get("order_id") or ""
    ).strip()
    if not oid:
        return None
    raw = run_product_purchase(
        text or "确认支付", action="pay", order_id=oid, session_id=sid
    )["answer"]
    return _product_bypass_result(
        sid, raw, action_line=f"支付卡旁路 pay order_id={oid}"
    )


def try_handle_product_text_select(
    session_id: str, message: str
) -> dict[str, Any] | None:
    """选品阶段：用户话能唯一对上本轮目录 sku → 与点商品卡同一条旁路。

    不对口语句式做枚举扩写；只拿 MCP 目录做解析，对不上就返回 None 交给模型。
    """
    sid = (session_id or "").strip()
    text = (message or "").strip()
    if not sid or not text:
        return None
    pending = _PENDING.get(sid) or {}
    if pending.get("stage") != "select_sku":
        return None
    sku = _pick_sku("", text, pending)
    if not sku:
        return None
    logger.info(
        "[商品] 目录命中选品旁路 | message=%r | sku_id=%s",
        text[:40],
        sku,
    )
    raw = run_product_purchase(
        text, action="select", sku_id=sku, session_id=sid
    )["answer"]
    return _product_bypass_result(
        sid, raw, action_line=f"目录命中选品旁路 select sku_id={sku}"
    )


def _normalize_action(action: str) -> str:
    a = (action or "").strip().lower()
    aliases = {
        "begin": "start",
        "list": "estimate",
        "order": "select",
        "buy": "select",
        "confirm": "pay",
        "confirm_pay": "pay",
        "payment": "pay",
    }
    a = aliases.get(a, a)
    return a if a in _ACTIONS else "start"


def _parse_json(raw: str) -> Any:
    try:
        return json.loads((raw or "").strip())
    except json.JSONDecodeError:
        return None


def _detect_spu(text: str) -> str | None:
    """买卡 / 超级版意图 → super；否则 None。"""
    t = _normalize_user_text(text).lower()
    if not t:
        return None
    if any(
        k in t
        for k in (
            "超级版",
            "超级卡",
            "买卡",
            "买个卡",
            "3天",
            "三天",
            "5天",
            "五天",
            "7天",
            "七天",
            "15天",
            "十五天",
        )
    ) or "super" in t:
        return "super"
    return None


def _detect_sku(text: str, catalog: list[dict[str, Any]] | None = None) -> str | None:
    """对照 MCP 目录识别口语/点卡；无目录则无法解析（不再使用写死别名表）。"""
    return _resolve_sku_against_catalog(catalog or [], text=text)


def _text_has_needle(text: str, needle: str) -> bool:
    """名称片段是否出现在用户话里；避免「5天」误伤「15天」、「五」误伤「十五」。"""
    if not needle or not text:
        return False
    m = re.fullmatch(r"(\d+)天(?:卡)?", needle)
    if m:
        n = m.group(1)
        return bool(re.search(rf"(?<!\d){re.escape(n)}\s*天", text))
    m_cn = re.fullmatch(r"(十五|三|五|七)天(?:卡)?", needle)
    if m_cn:
        cn = m_cn.group(1)
        if cn == "五":
            return bool(re.search(r"(?<!十)五\s*天", text))
        return bool(re.search(rf"{cn}\s*天", text))
    return needle in text


def _resolve_sku_by_days(catalog: list[dict[str, Any]], text: str) -> str | None:
    """按用户提到的天数对齐 catalog.cardType / 名称天数。"""
    days = _days_mentioned_in_text(text, catalog=catalog)
    if not days:
        return None
    hits: list[str] = []
    for d in days:
        for it in catalog:
            if _card_type_days(it) != d:
                continue
            sid = str(it.get("skuId") or "").strip()
            if sid:
                hits.append(sid)
    uniq = list(dict.fromkeys(hits))
    return uniq[0] if len(uniq) == 1 else None


def _resolve_sku_against_catalog(
    catalog: list[dict[str, Any]], *, sku_id: str = "", text: str = ""
) -> str | None:
    """只用 MCP 预估返回的 SKU 列表解析；目录为空则无法解析。"""
    if not catalog:
        return None

    raw_text = _normalize_user_text(text)

    # 1) 用户口语天数（优先于模型可能传错的 sku_id）
    if raw_text:
        by_day = _resolve_sku_by_days(catalog, raw_text)
        if by_day:
            return by_day

    # 2) 参数 / 整句 id（含 SUPER_15 → SUPER-15D 这类模糊）
    for raw in (sku_id, text):
        if not (raw or "").strip():
            continue
        hit = _match_sku_id_in_catalog(raw.strip(), catalog)
        if hit:
            return hit
        m = re.search(r"[A-Za-z][A-Za-z0-9_-]{2,}", raw)
        if m:
            hit = _match_sku_id_in_catalog(m.group(0), catalog)
            if hit:
                return hit

    # 3) 目录商品名 / 名称片段
    if not raw_text:
        return None
    hits: list[str] = []
    for it in catalog:
        sid = str(it.get("skuId") or "").strip()
        if not sid:
            continue
        if sid.lower() in raw_text.lower():
            hits.append(sid)
            continue
        days = _card_type_days(it)
        for needle in _name_needles(str(it.get("name") or ""), days):
            if _text_has_needle(raw_text, needle):
                hits.append(sid)
                break
    uniq = list(dict.fromkeys(hits))
    return uniq[0] if len(uniq) == 1 else None


def _resolve_explicit_sku(
    sku_id: str,
    text: str,
    pending: dict[str, Any] | None = None,
    *,
    spu_type: str = "",
) -> str | None:
    """只信 MCP 目录：pending.skus，或按 SPU 现拉 estimateProduct。

    用户已点名天数但对不上目录时，不回落模型瞎传的 sku_id（避免买成别的天数）。
    目录仍为空时，若调用方给了裸 skuId（点卡回传），原样交给 createProductOrder 由 MCP 校验。
    """
    catalog = _ensure_catalog(pending, spu_type=spu_type, text=text)
    if catalog:
        from_text = _resolve_sku_against_catalog(catalog, text=text)
        if from_text:
            return from_text
        if _days_mentioned_in_text(text, catalog=catalog):
            return None
        from_id = _resolve_sku_against_catalog(catalog, sku_id=sku_id, text="")
        if from_id:
            return from_id
        return None
    raw = (sku_id or "").strip()
    if raw and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{1,31}", raw):
        return raw
    return None


def _sku_not_matched_payload(
    catalog: list[dict[str, Any]], *, user_text: str = "", sku_id: str = ""
) -> dict[str, Any]:
    """选错/说了不存在的商品：保留商品卡，引导怎么描述。"""
    labels = _catalog_choice_labels(catalog)
    guide = _sku_match_guide(catalog)
    asked = _days_mentioned_in_text(user_text)
    asked_hint = ""
    if asked:
        asked_hint = f"你提到的是「{asked[0]}天」，但不在可售列表里。"
    elif (sku_id or "").strip():
        asked_hint = f"未找到商品「{sku_id.strip()}」。"
    else:
        asked_hint = "没有识别到你要的那一款。"
    return {
        "status": "sku_not_matched",
        "error": "sku_not_matched",
        "asked_days": asked,
        "sku_id": (sku_id or "").strip() or None,
        "available": labels,
        "hint": f"{asked_hint}{guide}",
        "ui": "product_cards",
    }


def _detect_order_id(text: str) -> str | None:
    m = re.search(r"(PO-[A-Z0-9]{6,})", (text or "").upper())
    return m.group(1) if m else None


def _json_out(payload: dict[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False)


def _format_expire(ts: Any) -> str:
    try:
        n = int(ts)
        if n <= 0:
            return ""
        # 毫秒或秒
        if n < 10_000_000_000:
            n *= 1000
        from datetime import datetime

        return datetime.fromtimestamp(n / 1000).strftime("%Y.%m.%d %H:%M")
    except (TypeError, ValueError, OSError):
        return ""


def _active_vip_hint(vip: dict[str, Any]) -> str:
    label = str(vip.get("cardTypeLabel") or "").strip()
    if not label and vip.get("cardType") is not None:
        label = f"{vip.get('cardType')}天卡"
    if not label:
        label = "超级版"
    expire = _format_expire(vip.get("expireTime"))
    income = str(vip.get("minAddIncome") or "").strip()
    parts = [f"你当前已有生效中的热力图超级版「{label}」"]
    if expire:
        parts.append(f"，有效期至 {expire}")
    if income:
        parts.append(f"，承诺最少增收 {income} 元+")
    parts.append("。无需重复购买。")
    return "".join(parts)


def _active_vip_success_option(vip: dict[str, Any]) -> dict[str, Any]:
    """复用前端生效中会员卡样式。"""
    label = str(vip.get("cardTypeLabel") or "").strip() or "超级版"
    return {
        "kind": "success",
        "orderId": str(vip.get("cardNo") or "ACTIVE"),
        "skuId": "",
        "title": "热力图超级版",
        "subtitle": label,
        "summary": _active_vip_hint(vip),
        "paid": 0,
        "coupon": 0,
        "cardType": vip.get("cardType"),
        "cornerMark": "",
        "sellingPrice": "",
        "crossedPrice": "",
        "minAddIncome": vip.get("minAddIncome") or "",
        "expireTime": vip.get("expireTime"),
        "cardNo": vip.get("cardNo") or "",
    }


def _estimate_and_cards(session_id: str, user_text: str) -> str:
    pending = _PENDING.get(session_id) or {}
    payload = _estimate_payload(pending)
    if payload is None:
        logger.warning(
            "[商品] 缺司机号，无法 estimate | sid=%s | 请在 brain/.env 配置试调司机号",
            session_id,
        )
        _PENDING[session_id] = {"stage": "need_driver_no", "original_text": user_text}
        return _json_out(
            {
                "status": "need_driver_no",
                "hint": "服务端暂未就绪司机身份，无法预估；请勿向用户索要司机编号，引导稍后重试",
            }
        )
    raw = _call_limbs("estimateProduct", payload)
    parsed = _parse_json(raw)
    if isinstance(parsed, dict) and parsed.get("ok") is False:
        return _json_out({"status": "error", "error": parsed.get("error"), "raw": parsed})

    driver_no = int(payload["driverNo"])
    home = parsed if isinstance(parsed, dict) else {}
    active = home.get("activeVip") if isinstance(home.get("activeVip"), dict) else None
    has_active = bool(home.get("hasActiveVip")) or active is not None

    # 已有生效中超级版：只描述，不出可购商品卡
    if has_active:
        vip = active or {"cardTypeLabel": "超级版"}
        option = _active_vip_success_option(vip)
        _PENDING[session_id] = {
            "stage": "active_vip",
            "spu_type": "super",
            "driver_no": driver_no,
            "original_text": user_text,
            "active_vip": vip,
            "skus": [],
            "options": [option],
            "emit_options": True,
        }
        return _json_out(
            {
                "status": "has_active_vip",
                "driver_no": driver_no,
                "active_vip": vip,
                "ui": "active_vip_card",
                "hint": _active_vip_hint(vip),
            }
        )

    items = _skus_from_estimate(raw)
    if not items:
        return _json_out({"status": "error", "error": "empty_estimate", "raw": raw})

    options = []
    for it in items:
        if not isinstance(it, dict):
            continue
        sku_id = str(it.get("skuId") or "")
        name = str(it.get("name") or sku_id)
        price = it.get("price")
        card_type = it.get("cardType")
        options.append(
            {
                "kind": "product",
                "skuId": sku_id,
                "orderId": "",
                "title": name,
                "subtitle": f"¥{price}" if price is not None else "",
                "summary": f"{name} · ¥{price}",
                "paid": price,
                "coupon": 0,
                # senses 热力图超级版套餐卡
                "cardType": card_type,
                "cornerMark": it.get("cornerMark") or "",
                "sellingPrice": it.get("sellingPrice") or ("" if price is None else str(price)),
                "crossedPrice": it.get("crossedPrice") or "",
                "minAddIncome": it.get("minAddIncome") or "",
                "firstBuyFlag": it.get("firstBuyFlag"),
            }
        )

    _PENDING[session_id] = {
        "stage": "select_sku",
        "spu_type": "super",
        "driver_no": driver_no,
        "original_text": user_text,
        "skus": items,
        "options": options,
        "emit_options": True,
    }
    _clear_peer_workplace_pending(session_id)
    return _json_out(
        {
            "status": "need_select_sku",
            "spu_type": "super",
            "driver_no": driver_no,
            "options_count": len(options),
            "available": _catalog_choice_labels(items),
            "ui": "product_cards",
            "hint": "前端卡片展示商品；你只需一句引导点选；用户口语按天数对齐可售列表",
        }
    )


def _order_error_payload(
    pending: dict[str, Any],
    data: dict[str, Any] | None,
    raw: Any,
) -> dict[str, Any]:
    """把 MCP 下单失败结构化，便于模型按场景安抚/改选。"""
    err = "order_failed"
    message = ""
    hint = ""
    rpc_code = ""
    if isinstance(data, dict):
        err = str(data.get("error") or err)
        message = str(data.get("message") or "")
        hint = str(data.get("hint") or "")
        rpc_code = str(data.get("rpcCode") or "")
    # 待支付等：留在选品阶段，重新推商品卡方便改选
    catalog = _pending_catalog(pending)
    options = pending.get("options") or []
    if catalog and isinstance(options, list) and options:
        # 仅保留商品卡
        product_opts = [x for x in options if isinstance(x, dict) and x.get("kind") == "product"]
        if not product_opts:
            product_opts = []
            for it in catalog:
                sid = str(it.get("skuId") or "")
                product_opts.append(
                    {
                        "kind": "product",
                        "skuId": sid,
                        "orderId": "",
                        "title": it.get("name") or sid,
                        "subtitle": f"¥{it.get('price')}" if it.get("price") is not None else "",
                        "summary": str(it.get("name") or sid),
                        "paid": it.get("price"),
                        "coupon": 0,
                        "cardType": it.get("cardType"),
                        "cornerMark": it.get("cornerMark") or "",
                        "sellingPrice": it.get("sellingPrice") or "",
                        "crossedPrice": it.get("crossedPrice") or "",
                        "minAddIncome": it.get("minAddIncome") or "",
                        "firstBuyFlag": it.get("firstBuyFlag"),
                    }
                )
        pending["stage"] = "select_sku"
        pending["options"] = product_opts
        pending["emit_options"] = True
        pending.pop("order_id", None)

    if not hint:
        if err == "pending_unpaid_order":
            hint = (
                "下单失败：存在待支付订单。请告知用户先完成或取消原待支付单，"
                "或改选其他可售天数卡后重试；可售："
                + "、".join(_catalog_choice_labels(catalog) or ["见商品卡"])
            )
        elif err == "sku_unavailable":
            hint = "该卡暂不可售（库存/同步中），请引导用户改选其他天数卡或稍后重试。"
        elif err == "already_active_vip":
            hint = "司机已有生效中超级版，请改用 start/estimate 查询并描述当前卡，禁止再下单。"
        elif message:
            hint = f"下单失败：{message}"
        else:
            hint = "下单失败，请根据错误信息引导用户改选或稍后重试。"

    return {
        "status": "error",
        "error": err,
        "rpcCode": rpc_code or None,
        "message": message or None,
        "hint": hint,
        "available": _catalog_choice_labels(catalog),
        "ui": "product_cards" if catalog else None,
        "raw": data if data is not None else raw,
    }


def _create_order_and_pay_card(session_id: str, sku_id: str, user_text: str) -> str:
    pending = _PENDING.get(session_id) or {}
    driver_no = _driver_no(pending)
    if driver_no is None:
        return _json_out(
            {
                "status": "error",
                "error": "driver_no_required",
                "hint": "服务端暂未就绪司机身份，无法下单；请勿向用户索要编号",
            }
        )
    # 口语「买7天」常把 estimate 短路成 select：目录可能刚现拉、还没进 pending
    catalog = _ensure_catalog(pending, text=user_text)
    pending = _bind_catalog(session_id, pending, catalog)
    catalog = _pending_catalog(pending) or catalog
    sku_obj = next(
        (x for x in catalog if str(x.get("skuId") or "") == sku_id),
        None,
    )
    if not isinstance(sku_obj, dict):
        return _json_out(
            {
                "status": "error",
                "error": "sku_not_in_catalog",
                "sku_id": sku_id,
                "available": _catalog_choice_labels(catalog),
                "hint": "请先预估再点选本轮返回的 skuId；或直接说可售天数（3/7/15天卡）",
            }
        )
    raw = _call_limbs(
        "createProductOrder",
        {
            "driverNo": driver_no,
            "skuId": sku_id,
            "skuJson": json.dumps(sku_obj, ensure_ascii=False),
        },
    )
    data = _parse_json(raw)
    if not isinstance(data, dict) or data.get("ok") is False:
        return _json_out(_order_error_payload(pending, data if isinstance(data, dict) else None, raw))

    order_id = str(data.get("orderId") or "")
    name = str(data.get("name") or sku_obj.get("name") or sku_id)
    price = data.get("price")
    if price is None:
        price = sku_obj.get("price")
    selling = sku_obj.get("sellingPrice") or ("" if price is None else str(price))
    crossed = sku_obj.get("crossedPrice") or ""
    options = [
        {
            "kind": "pay",
            "orderId": order_id,
            "skuId": sku_id,
            "title": name,
            "subtitle": f"应付 ¥{selling or price}",
            "summary": f"订单 {order_id} · {name} · ¥{selling or price}",
            "paid": price,
            "coupon": 0,
            # senses 下单确认卡（热力图超级版）
            "cardType": sku_obj.get("cardType"),
            "cornerMark": sku_obj.get("cornerMark") or "",
            "sellingPrice": selling,
            "crossedPrice": crossed,
            "minAddIncome": sku_obj.get("minAddIncome") or "",
            "firstBuyFlag": sku_obj.get("firstBuyFlag"),
            "payPrice": data.get("payPrice") or selling,
        }
    ]
    pending.update(
        {
            "stage": "confirm_pay",
            "spu_type": "super",
            "driver_no": driver_no,
            "sku_id": sku_id,
            "card_type": sku_obj.get("cardType"),
            "min_add_income": sku_obj.get("minAddIncome") or "",
            "corner_mark": sku_obj.get("cornerMark") or "",
            "selling_price": selling,
            "crossed_price": crossed,
            "order_id": order_id,
            "order": data,
            "original_text": user_text,
            "options": options,
            "emit_options": True,
        }
    )
    _PENDING[session_id] = pending
    return _json_out(
        {
            "status": "need_confirm_pay",
            "order_id": order_id,
            "sku_id": sku_id,
            "name": name,
            "price": price,
            "ui": "pay_card",
            "hint": "前端卡片确认支付；你只需一句引导",
        }
    )


def _pay_and_success_card(session_id: str, order_id: str, user_text: str) -> str:
    raw = _call_limbs("confirmProductPay", {"orderId": order_id})
    data = _parse_json(raw)
    if not isinstance(data, dict) or data.get("ok") is False:
        err = data.get("error") if isinstance(data, dict) else "pay_failed"
        return _json_out({"status": "error", "error": err, "raw": data or raw})

    prev = _PENDING.get(session_id) or {}
    prev_opts = prev.get("options") if isinstance(prev.get("options"), list) else []
    prev_pay = next(
        (x for x in prev_opts if isinstance(x, dict) and x.get("kind") == "pay"),
        {},
    )
    if not isinstance(prev_pay, dict):
        prev_pay = {}
    name = str(data.get("name") or prev_pay.get("title") or "")
    price = data.get("price")
    if price is None:
        price = prev_pay.get("paid")
    paid_sku = str(data.get("skuId") or prev.get("sku_id") or prev_pay.get("skuId") or "")
    selling = data.get("sellingPrice") or prev_pay.get("sellingPrice") or prev.get(
        "selling_price"
    ) or ("" if price is None else str(price))
    # 天数/增收：buy 返回 → 支付卡 → 下单时 pending，避免前端缺字段默认成 3 天
    card_type = data.get("cardType")
    if card_type is None:
        card_type = prev_pay.get("cardType")
    if card_type is None:
        card_type = prev.get("card_type")
    if card_type is None and paid_sku:
        for it in _pending_catalog(prev):
            if str(it.get("skuId") or "") == paid_sku:
                card_type = it.get("cardType")
                break
    min_income = (
        data.get("minAddIncome")
        or prev_pay.get("minAddIncome")
        or prev.get("min_add_income")
        or ""
    )
    options = [
        {
            "kind": "success",
            "orderId": order_id,
            "skuId": paid_sku,
            "title": "热力图超级版",
            "subtitle": f"{name} · ¥{selling or price}" if name else f"订单 {order_id}",
            "summary": f"已支付成功 · {name} · 订单 {order_id}",
            "paid": price,
            "coupon": 0,
            # senses 支付成功会员卡
            "cardType": card_type,
            "cornerMark": prev_pay.get("cornerMark")
            or prev.get("corner_mark")
            or "",
            "sellingPrice": selling,
            "crossedPrice": data.get("crossedPrice")
            or prev_pay.get("crossedPrice")
            or prev.get("crossed_price")
            or "",
            "minAddIncome": min_income,
            "firstBuyFlag": data.get("firstBuyFlag")
            if data.get("firstBuyFlag") is not None
            else prev_pay.get("firstBuyFlag"),
            "expireTime": data.get("expireTime"),
            "cardNo": data.get("cardNo") or "",
        }
    ]
    _PENDING[session_id] = {
        "stage": "done",
        "order_id": order_id,
        "order": data,
        "original_text": user_text,
        "options": options,
        "emit_options": True,
    }
    return _json_out(
        {
            "status": "paid",
            "order_id": order_id,
            "name": name,
            "price": price,
            "ui": "success_card",
            "hint": "前端展示成功卡；转告用户购买成功即可",
        }
    )


def run_product_purchase(
    user_request: str,
    *,
    action: str = "start",
    spu_type: str = "",
    sku_id: str = "",
    order_id: str = "",
    session_id: str = "",
) -> dict[str, Any]:
    """同步状态机入口；返回 answer=给模型看的 JSON 字符串。"""
    sid = (session_id or "").strip()
    if not sid:
        return {"answer": _json_out({"status": "error", "error": "no_session"})}

    act = _normalize_action(action)
    text = user_request or ""
    pending = _PENDING.get(sid) or {}

    logger.info(
        "product action | sid=%s | action=%s | spu=%s | sku=%s | order=%s | stage=%s",
        sid,
        act,
        spu_type,
        sku_id,
        order_id,
        pending.get("stage"),
    )

    if act == "cancel":
        _PENDING.pop(sid, None)
        return {"answer": _json_out({"status": "cancelled"})}

    # 进入售卖流程时清掉误触的退款 pending，避免 SSE 被订单卡盖住
    if act in ("start", "estimate", "select", "pay"):
        clear_pending_refund(sid)

    stage = pending.get("stage")
    sku = _pick_sku(sku_id, text, pending, spu_type=spu_type)

    # 显式 SKU：把误调的 start/estimate 收成 select（confirm_pay 除外，交给门禁）
    if (
        sku
        and act in ("start", "estimate", "select")
        and stage != "confirm_pay"
        and (
            act == "select"
            or _sku_explicit(sku_id, text, pending, spu_type=spu_type)
        )
    ):
        act = "select"

    if act not in _allowed_actions(stage):
        return {
            "answer": _json_out(
                {
                    "status": "error",
                    "error": "illegal_action",
                    "action": act,
                    "stage": stage,
                    "allowed": sorted(_allowed_actions(stage)),
                    "hint": (
                        f"当前阶段 {stage or 'idle'} 不允许 action={act}；"
                        f"只许 {', '.join(sorted(_allowed_actions(stage)))}"
                    ),
                }
            )
        }

    if act == "select":
        if sku:
            return {"answer": _create_order_and_pay_card(sid, sku, text)}
        catalog = _ensure_catalog(pending, spu_type=spu_type, text=text)
        if catalog:
            # 选错/说了目录外商品：保留/重推商品卡 + 引导描述
            payload = _sku_not_matched_payload(catalog, user_text=text, sku_id=sku_id)
            # 重建商品 options 便于前端继续点选
            product_opts = []
            for it in catalog:
                sid_i = str(it.get("skuId") or "")
                product_opts.append(
                    {
                        "kind": "product",
                        "skuId": sid_i,
                        "orderId": "",
                        "title": it.get("name") or sid_i,
                        "subtitle": f"¥{it.get('price')}" if it.get("price") is not None else "",
                        "summary": str(it.get("name") or sid_i),
                        "paid": it.get("price"),
                        "coupon": 0,
                        "cardType": it.get("cardType"),
                        "cornerMark": it.get("cornerMark") or "",
                        "sellingPrice": it.get("sellingPrice") or "",
                        "crossedPrice": it.get("crossedPrice") or "",
                        "minAddIncome": it.get("minAddIncome") or "",
                        "firstBuyFlag": it.get("firstBuyFlag"),
                    }
                )
            pending = dict(pending)
            pending.update(
                {
                    "stage": "select_sku",
                    "skus": catalog,
                    "options": product_opts,
                    "emit_options": True,
                    "original_text": text,
                }
            )
            if _driver_no(pending) is not None:
                pending["driver_no"] = _driver_no(pending)
            _PENDING[sid] = pending
            return {"answer": _json_out(payload)}
        return {
            "answer": _json_out(
                {
                    "status": "error",
                    "error": "sku_required",
                    "hint": "需要先预估出商品；请让用户点商品卡，或说「3天卡/7天卡/15天卡」",
                }
            )
        }

    if act in ("start", "estimate"):
        return {"answer": _estimate_and_cards(sid, text)}

    if act == "pay":
        pending_oid = str(pending.get("order_id") or "").strip()
        oid = (order_id or "").strip() or _detect_order_id(text) or pending_oid
        if stage == "confirm_pay" and pending_oid:
            if oid and oid != pending_oid:
                return {
                    "answer": _json_out(
                        {
                            "status": "error",
                            "error": "order_mismatch",
                            "expected": pending_oid,
                            "got": oid,
                            "hint": f"请支付当前订单 {pending_oid}",
                        }
                    )
                }
            oid = pending_oid
        if not oid:
            return {
                "answer": _json_out(
                    {
                        "status": "error",
                        "error": "order_required",
                        "hint": "需要 order_id，或让用户点确认支付卡",
                    }
                )
            }
        return {"answer": _pay_and_success_card(sid, oid, text)}

    return {"answer": _json_out({"status": "error", "error": "unknown_action", "action": act})}


def _sku_explicit(
    sku_id: str,
    text: str,
    pending: dict[str, Any],
    *,
    spu_type: str = "",
) -> bool:
    """是否已点名具体 SKU（相对「只要超级版」这种只到 SPU）。"""
    catalog = _ensure_catalog(pending, spu_type=spu_type, text=text)
    if not catalog:
        return bool((sku_id or "").strip())
    if _resolve_sku_against_catalog(catalog, text=text):
        return True
    if (sku_id or "").strip() and _resolve_sku_against_catalog(
        catalog, sku_id=sku_id, text=""
    ):
        return True
    return False


def _pick_sku(
    sku_id: str,
    text: str,
    pending: dict[str, Any],
    *,
    spu_type: str = "",
) -> str | None:
    """解析真实 skuId；只来自 MCP 目录匹配。"""
    return _resolve_explicit_sku(sku_id, text, pending, spu_type=spu_type)


def _product_sync(
    user_request: str,
    action: str = "start",
    spu_type: str = "",
    sku_id: str = "",
    order_id: str = "",
    session_id: str = "",
) -> str:
    sid = get_current_session_id() or (session_id or "").strip()
    return str(
        run_product_purchase(
            user_request,
            action=action,
            spu_type=spu_type,
            sku_id=sku_id,
            order_id=order_id,
            session_id=sid,
        )["answer"]
    )


@tool("productPurchase")
async def product_purchase(
    user_request: str,
    action: str = "start",
    spu_type: str = "",
    sku_id: str = "",
    order_id: str = "",
    session_id: str = "",
) -> str:
    """司机商品售卖编排（须先调用 product_purchase 加载手册）。只返回 JSON 事实。

    与 product_purchase（下划线）不同：那是加载 .md；本工具推进状态机。

    重要：司机编号由服务端自动注入，禁止向用户索要司机编号/编码。
    用户说「买超级版/买卡」时立刻 action=start（或 estimate），不要先反问。

    action：
    - start / estimate：先查生效中卡；无卡才出商品卡（司机号服务端自动带）
    - select：按用户描述/sku_id 对齐本轮目录后下单；对不上返回 sku_not_matched
    - pay：order_id → 支付并出成功卡
    - cancel：退出

    session_id 禁止编造。
    """
    import asyncio

    return await asyncio.to_thread(
        _product_sync,
        user_request,
        action,
        spu_type,
        sku_id,
        order_id,
        session_id,
    )
