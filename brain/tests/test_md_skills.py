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
    assert "product-purchase" in names
    assert "trip-appeal" in names
    assert "ride-hail" in names
    wr = next(s for s in skills if s.name == "workplace-repair")
    assert "报修" in wr.description or "工位" in wr.description
    assert "workplaceRepair" in wr.body
    assert wr.tool_name == "workplace_repair"
    pp = next(s for s in skills if s.name == "product-purchase")
    assert pp.tool_name == "product_purchase"
    assert "productPurchase" in pp.body
    rh = next(s for s in skills if s.name == "ride-hail")
    assert rh.tool_name == "ride_hail"
    assert "rideHail" in rh.body


def test_md_skill_tools_registered():
    tools = build_md_skill_tools()
    names = {t.name for t in tools}
    assert "workplace_repair" in names
    assert "product_purchase" in names
    assert "trip_appeal" in names
    assert "ride_hail" in names
    assert "submitWorkplaceTicket" not in names
    activate = next(t for t in tools if t.name == "workplace_repair")
    text = activate.invoke({"note": "显示器黑屏"})
    assert "工位报修" in text
    assert "workplaceRepair" in text
    buy = next(t for t in tools if t.name == "product_purchase")
    buy_text = buy.invoke({"note": "买个卡"})
    assert "商品售卖" in buy_text
    assert "productPurchase" in buy_text
    ride = next(t for t in tools if t.name == "ride_hail")
    ride_text = ride.invoke({"note": "我要打车"})
    assert "打车" in ride_text
    assert "rideHail" in ride_text


def test_code_skill_workplace_repair_on_menu():
    menu = {t.name for t in collect_tools()}
    assert "workplaceRepair" in menu
    assert "workplace_repair" in menu
    assert "productPurchase" in menu
    assert "product_purchase" in menu
    assert "tripAppeal" in menu
    assert "trip_appeal" in menu
    assert "rideHail" in menu
    assert "ride_hail" in menu
    assert "mcp_submitTripAppeal" not in menu
    assert "mcp_getAsyncTask" not in menu
    assert "mcp_createRepairTicket" not in menu
    assert "mcp_estimateProduct" not in menu
    assert "mcp_searchRidePoi" not in menu
    assert "mcp_createRideOrder" not in menu


def test_catalog_is_short_not_full_manual():
    catalog = md_skill_catalog_for_prompt()
    assert "workplace_repair" in catalog
    assert "product_purchase" in catalog
    assert "【已加载文档型技能" not in catalog
    summaries = list_md_skill_summaries()
    assert any(s["name"] == "workplace-repair" for s in summaries)
    assert any(s["name"] == "product-purchase" for s in summaries)
