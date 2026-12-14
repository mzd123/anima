"""依次跑五种做法。在 brain 目录执行：`.venv/bin/python -m demo`。

单跑意图路由：`.venv/bin/python -m demo.intent_agents`
五则边界案例（调用大模型，工具走本地 limbs）：`.venv/bin/python -m demo.cases`
"""

from demo.anima_style import main as anima_main
from demo.deep_agent import main as deep_main
from demo.intent_agents import main as intent_main
from demo.langchain_react import main as react_main
from demo.langgraph_flow import main as graph_main


def main() -> None:
    anima_main()
    react_main()
    graph_main()
    deep_main()
    intent_main()


if __name__ == "__main__":
    main()
