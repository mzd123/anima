"""工具英文名 → 普通人能看懂的中文过程名。"""

from __future__ import annotations

# 文档型「加载手册」用下划线；状态机「推进流程」用驼峰 —— 别混。
TOOL_ALIASES: dict[str, str] = {
    # 工位报修
    "workplace_repair": "加载工位报修手册",
    "workplaceRepair": "推进工位报修流程",
    "getDefaultSeat": "查询默认工位",
    "listNearbySeats": "查询附近工位",
    "listSeatAssets": "查询工位资产列表",
    "getSeatAsset": "查询单个资产详情",
    "checkSpareStock": "检查备件库存",
    "createRepairTicket": "创建报修工单",
    "assignEngineer": "指派维修工程师",
    "executeRepairTicket": "执行报修建单编排",
    # 商品售卖
    "product_purchase": "加载商品售卖手册",
    "productPurchase": "推进商品购买流程",
    "trip_appeal": "加载行程申诉手册",
    "tripAppeal": "发起行程判责申诉",
    "ride_hail": "加载打车手册",
    "rideHail": "推进打车流程",
    "searchRidePoi": "搜索打车地点",
    "estimateRide": "预估打车价格",
    "createRideOrder": "创建打车订单",
    "queryRideOrder": "查询打车行程",
    "cancelRideOrder": "取消打车订单",
    "submitTripAppeal": "提交行程申诉",
    "getAsyncTask": "查询异步任务进度",
    # 退款
    "refund": "推进退款流程",
    "getLatestOrder": "查询最近订单",
    "getOrder": "查询订单详情",
    "lookupPayChannel": "查询支付渠道",
    "submitRefund": "提交退款申请",
    "executeRefund": "执行退款编排",
    # 其它演示技能
    "askCompetitor": "竞品对比问答",
    "getCompetitorPage": "获取竞品页面",
    "getPaymentDiff": "对比支付差异",
    "reviewChange": "变更评审",
    "planTrip": "行程规划",
    "searchFlights": "搜索航班",
    "searchHotels": "搜索酒店",
    "askLogs": "日志排查问答",
    "queryLogs": "查询日志",
    # 联网检索（Tavily 远程 MCP）
    "tavily_search": "Tavily 联网搜索",
}


def tool_alias(name: str) -> str:
    key = (name or "").strip()
    return TOOL_ALIASES.get(key, key or "未知工具")


def tool_label(name: str) -> str:
    """展示用：中文别名(英文名)；无别名时只回英文名。"""
    key = (name or "").strip()
    if not key:
        return "未知工具"
    alias = TOOL_ALIASES.get(key)
    if not alias or alias == key:
        return key
    return f"{alias}({key})"
