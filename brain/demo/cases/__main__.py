"""按讨论顺序打印五则案例。在 brain 目录执行：`.venv/bin/python -m demo.cases`。

父子非用不可的三则，都是因为要另开一份用完即弃的对话：
    1. refund_gate           填退款参数的模型不能看见「全额退」
    2. context_isolation     读原始网页的轮次不能留在父对话里
    3. separate_judgment     审查的新对话里不能有实现者的推理
不必父子的一则：
    4. exclusion_list        否决短记录要留在决策者自己的上下文里
和案例二同一原因的一则：
    5. context_pollution     读日志原文的轮次不能留在主对话里
"""

from demo.cases.context_isolation import main as isolation_main
from demo.cases.context_pollution import main as pollution_main
from demo.cases.exclusion_list import main as exclusion_main
from demo.cases.refund_gate import main as refund_main
from demo.cases.separate_judgment import main as judgment_main


def main() -> None:
    refund_main()
    isolation_main()
    judgment_main()
    exclusion_main()
    pollution_main()


if __name__ == "__main__":
    main()
