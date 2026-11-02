"""请求/响应 DTO（Pydantic ≈ Java 的 record / Lombok 入参出参）。"""

from pydantic import BaseModel, Field


class ChatRequest(BaseModel):
    """发问入参。注意：鉴权 token 在 Header，不在这里。"""

    message: str = Field(..., min_length=1, description="用户问题")
    session_id: str | None = Field(default=None, description="会话 ID，空则服务端新建")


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
    """可选卡片。kind 区分样式：order=订单价券；asset/seat=设备/工位（无金额）。"""

    orderId: str  # 点击后回传的主键（订单号 / 资产号 / T3-12-08）
    kind: str = "order"  # order | asset | seat
    paid: float | int | None = None
    coupon: float | int | None = None
    summary: str | None = None
    title: str | None = None  # 设备名 / 工位标签
    subtitle: str | None = None  # 次要说明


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
