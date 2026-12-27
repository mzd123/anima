"""请求/响应 DTO（Pydantic ≈ Java 的 record / Lombok 入参出参）。"""

from pydantic import BaseModel, Field


class ClientEvent(BaseModel):
    """前端点卡事件（旁路推进状态机，不经大模型猜下一步）。

    kind 枚举：
      product  商品卡，配合 skuId
      pay      支付卡，配合 orderId
      seat     工位卡，orderId=工位号（如 T3-12-08）
      asset    设备卡，orderId=资产号（如 AST-D01）
      order    退款订单卡，配合 orderId
      ride_poi / ride_vehicle / ride_confirm / ride_cancel  打车点卡
    """

    kind: str = Field(
        ...,
        description="product | pay | seat | asset | order | ride_poi | ride_vehicle | ride_confirm | ride_cancel",
    )
    skuId: str | None = Field(default=None, description="商品卡 skuId（kind=product）")
    orderId: str | None = Field(
        default=None,
        description="支付/退款订单号，或工位号/资产号（kind=pay|order|seat|asset）",
    )
    poiId: str | None = Field(default=None, description="打车地点卡 poiId（kind=ride_poi）")
    vehicleType: str | None = Field(
        default=None,
        description="打车车型编码 express|premier|discount（kind=ride_vehicle|ride_confirm）",
    )


class ChatRequest(BaseModel):
    """发问入参。注意：鉴权 token 在 Header，不在这里。"""

    message: str = Field(..., min_length=1, description="用户问题")
    session_id: str | None = Field(default=None, description="会话 ID，空则服务端新建")
    client_event: ClientEvent | None = Field(
        default=None,
        description="可选：商品/支付卡点击；服务端旁路推进状态机",
    )


class TokenUsage(BaseModel):
    """本轮 LLM token 用量（来自厂商或粗估）。"""

    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0


class ChatResponse(BaseModel):
    """同步问答出参。"""

    answer: str
    session_id: str
    model: str | None = None
    usage: TokenUsage | None = None


class TraceSegment(BaseModel):
    """ReAct 轨迹一段：thinking 或 actions。"""

    kind: str  # thinking | actions
    content: str = ""
    items: list[str] = Field(default_factory=list)


class OrderOption(BaseModel):
    """可选卡片。kind 区分样式与点击回传字段。

    - order/asset/seat：点击回传 orderId（订单号 / 资产号 / T3-12-08）
    - product：点击回传 skuId（无订单号）
    - pay/success：点击回传 orderId；skuId 仅展示
    """

    orderId: str = ""  # 订单/资产/工位主键；商品卡可空
    skuId: str | None = None  # 商品卡主键；支付/成功卡可选带上
    kind: str = "order"  # order | asset | seat | product | pay | success | ride_*
    poiId: str | None = None  # 打车地点卡
    vehicleType: str | None = None  # 打车车型卡
    paid: float | int | None = None
    coupon: float | int | None = None
    summary: str | None = None
    title: str | None = None  # 设备名 / 工位标签 / 商品名
    subtitle: str | None = None  # 次要说明
    # 热力图超级版 VIP 展示（历史回放 / SSE 落库后重载需保留）
    cardType: int | str | None = None
    cornerMark: str | None = None
    sellingPrice: str | float | int | None = None
    crossedPrice: str | float | int | None = None
    minAddIncome: str | float | int | None = None
    firstBuyFlag: bool | int | None = None
    payPrice: str | float | int | None = None
    expireTime: int | float | str | None = None
    cardNo: str | None = None


class ChatHistoryMessage(BaseModel):
    role: str
    content: str
    thinking: str = ""  # 兼容：拼接后的思考
    actions: list[str] = Field(default_factory=list)  # 兼容：扁平动作
    trace: list[TraceSegment] = Field(default_factory=list)  # ReAct 交替段
    options: list[OrderOption] = Field(default_factory=list)  # 可选卡片（历史回放）


class ChatHistoryResponse(BaseModel):
    """按问答 session 回放历史（与登录 TTL 无关）。"""

    session_id: str | None = None
    active: bool = False
    writable: bool = False
    messages: list[ChatHistoryMessage] = Field(default_factory=list)


class ChatSessionItem(BaseModel):
    session_id: str
    title: str
    last_at: str | None = None


class ChatSessionListResponse(BaseModel):
    sessions: list[ChatSessionItem] = Field(default_factory=list)
