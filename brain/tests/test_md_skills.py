"""文档型技能（Cursor 风格 SKILL.md）加载与注册。"""

from app.agent.md_skills import (
    build_md_skill_tools,
    discover_md_skills,
    list_md_skill_summaries,
    md_skill_catalog_for_prompt,
)
from app.agent.service import collect_tools


def test_discover_workplace_repair_skill():
    skills = discover_md_skills()
    names = {s.name for s in skills}
    assert "workplace-repair" in names
    wr = next(s for s in skills if s.name == "workplace-repair")
    assert "报修" in wr.description or "工位" in wr.description
    assert "workplaceRepair" in wr.body
    assert wr.tool_name == "workplace_repair"


def test_md_skill_tools_registered():
    tools = build_md_skill_tools()
    names = {t.name for t in tools}
    assert "workplace_repair" in names
    assert "submitWorkplaceTicket" not in names
    activate = next(t for t in tools if t.name == "workplace_repair")
    text = activate.invoke({"note": "显示器黑屏"})
    assert "工位报修" in text
    assert "workplaceRepair" in text


def test_code_skill_workplace_repair_on_menu():
    assert "workplaceRepair" in {t.name for t in collect_tools()}
    assert "workplace_repair" in {t.name for t in collect_tools()}
    assert "mcp_createRepairTicket" not in {t.name for t in collect_tools()}


def test_catalog_is_short_not_full_manual():
    catalog = md_skill_catalog_for_prompt()
    assert "workplace_repair" in catalog
    assert "【已加载文档型技能" not in catalog
    summaries = list_md_skill_summaries()
    assert any(s["name"] == "workplace-repair" for s in summaries)
