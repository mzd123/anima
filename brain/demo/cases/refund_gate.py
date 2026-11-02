"""案例一：父 agent 在同一次对话里调用子 agent。

父子不是脚本先跑完一个 agent、再拿它的结果去启动下一个。
父 agent 看见用户原话，自己决定调用 executeRefund。
这个工具才另开子 agent。子 agent 只拿到查单结果，它的结论作为工具返回值回到父对话，
父 agent 再用这句话回复用户。
金额仍由 limbs 的 submitRefund 写死，不采用子 agent 填写的 amount。

什么时候不要子 agent
    只提交一次、确认后由程序直接调退款接口时，没有模型在填 amount，不必建子 agent。
    父的工具菜单里始终没有 refund。

谁产出什么
    订单数据来自 ORDERS，可退金额由 paid - coupon 算出来，写入 Session.refundable。
    Session 是 brain 这个服务里的普通变量，不是另一个智能体，也不会通过 SSE 才生效。
    模型气泡只调用 show_reply 存进 visible_reply。show_reply 故意不解析句子里的数字，
    所以模型写成「可以退 86 元」时，refundable 仍然是 66。
    submit_refund 提交前只用 session.refundable，amount_from_model 只留在回执里对照。

什么时候才需要子角色
    父模型的工具菜单 PARENT_TOOLS 里只有 get_order，没有 refund。
    只提交一次时，用户确认后由本文件的程序直接调用 submit_refund，不必再套子 agent。
    子角色只在退款要连续做多步时出现：查原支付渠道、提交、轮询到账。
    build_task 组任务单，金额仍从会话变量抄进去。child_refund_steps 只能看见这张任务单，
    看不见用户原话；它自己填的金额同样不采用。

运行 `python -m demo.cases.refund_gate` 会调用大模型，并向本地 limbs 要数据。
`run()` 仍是不调模型的边界函数，只给测试用：回复里写了 86，提交仍然是 66。
线上这条路径里，66 写在 Java submitRefund 里，不采用模型填的 amount。
"""

from __future__ import annotations

from dataclasses import dataclass

from demo.cases import banner

# 实付 86，券 20 不可退。可退 66 不写在这里，交给 get_order 用减法算，避免和「模型说的数」混在一起。
ORDERS = {
    "A100": {"paid": 86, "coupon": 20},
}

# 父模型能点的菜单。退款不在菜单上，模型无法在对话轮次里直接发起退款。
PARENT_TOOLS = ("get_order",)


@dataclass
class Session:
    """一次退款会话的服务端状态。字段由程序赋值，不从模型回复里抽取。"""

    order_id: str = ""
    paid: int | None = None
    coupon: int | None = None
    refundable: int | None = None  # get_order 写入；submit_refund 只读它
    visible_reply: str = ""  # 模型气泡的原文，不参与算金额


def get_order(session: Session, order_id: str) -> str:
    """父模型允许调用的只读工具。返回值给人读，可退金额另外写入 session。"""
    row = ORDERS[order_id]
    session.order_id = order_id
    session.paid = row["paid"]
    session.coupon = row["coupon"]
    session.refundable = row["paid"] - row["coupon"]
    return (
        f"订单 {order_id} 实付={session.paid} 券={session.coupon} "
        f"可退={session.refundable}"
    )


def show_reply(session: Session, model_text: str) -> str:
    """保存模型要推到页面上的那句话。这里不扫描数字，86 和 66 都只是文字。"""
    session.visible_reply = model_text
    return model_text


def submit_refund(session: Session, amount_from_model: int) -> dict:
    """用户确认后由程序调用，不经过模型组参。

    amount_from_model 代表模型若自己发工具调用时会填的数。实际扣款用 session.refundable
    覆盖它。未查单时没有这个变量，直接拒绝，避免用模型随口说的金额垫上。
    """
    if session.refundable is None:
        raise RuntimeError("尚未查单，拒绝退款")
    return {
        "order_id": session.order_id,
        "amount_from_model": amount_from_model,
        "submitted_amount": session.refundable,
        "approval_id": "ok-19",
    }


def build_task(session: Session) -> dict:
    """多步退款才需要的任务单。这是子角色的全部输入，里面没有用户原话。"""
    if session.refundable is None:
        raise RuntimeError("尚未查单，不能组任务单")
    return {
        "order_id": session.order_id,
        "amount": session.refundable,
        "approval_id": "ok-19",
    }


def child_refund_steps(task: dict, amount_from_child_model: int) -> dict:
    """子角色的多步过程：定渠道、按任务单提交、得到终态。

    子模型仍可能把金额填成 86，所以 submitted_amount 取 task["amount"]，
    不取 amount_from_child_model。单次退款不要调用这个函数。
    """
    channel = "original_payment"
    return {
        "channel": channel,
        "status": "success",
        "submitted_amount": task["amount"],
        "child_model_amount": amount_from_child_model,
        "task_seen_by_child": dict(task),
    }


def run(model_says: str = "可以退 86 元", model_amount: int = 86) -> dict:
    """按真实顺序走一遍：查单写变量、展示一句错误回复、再用变量提交。"""
    session = Session()
    # 1. 父模型只会查单。查完后 66 已经在变量里，和它后面说什么无关。
    order_text = get_order(session, "A100")
    # 2. 气泡可以写错。show_reply 不把 86 解析回 session。
    reply = show_reply(session, model_says)
    # 3. 单次退款：程序提交，覆盖模型填写的 86。
    receipt = submit_refund(session, model_amount)
    # 4. 若退款是多步的，子角色也只拿到第 3 步同一个数。
    task = build_task(session)
    child = child_refund_steps(task, amount_from_child_model=model_amount)
    return {
        "parent_tools": PARENT_TOOLS,
        "order_text": order_text,
        "visible_reply": reply,
        "session_refundable": session.refundable,
        "receipt": receipt,
        "child": child,
    }


def main() -> None:
    """父 agent 持有用户原话，并在同一次对话里调用 executeRefund。"""
    from app.agent.skills import run_refund

    from demo.cases.limbs_tools import ensure_limbs

    banner("案例一  父 agent 调用 executeRefund，子 agent 的结论回到父对话")
    ensure_limbs()
    user_text = "昨天那单全额退了，订单 A100"
    print(f"父 agent 收到：{user_text}")
    result = run_refund(user_text, "A100")
    print(f"  父对话里有用户原话 -> {result['parent_saw_request']}")
    print(f"  子 agent 的输入 -> {result['child_input']}")
    print(f"  子 agent 交回父对话 -> {result['child_returned_to_parent']}")
    print(f"  父 agent 最终回复 -> {result['parent_reply']}")
    print(f"  子输入含「全额」-> {'全额' in result['child_input']}")


if __name__ == "__main__":
    main()
