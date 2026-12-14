package com.anima.mcp.tools;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.ai.tool.annotation.Tool;
import org.springframework.ai.tool.annotation.ToolParam;
import org.springframework.stereotype.Component;

import java.util.Map;

/**
 * 案例夹具。给 brain/demo/cases 的父子边界演示提供数据。
 * <p>
 * 返回值全部写死在本类里，不查库、不调外部接口。
 * brain 侧通过本地 REST {@code POST /api/tools/{name}} 调用，和正式 MCP Server 上的
 * {@code @Tool} 是同一批方法。
 * <p>
 * 退款金额不信任调用方传入的 amount：A100 的可退额在这里写成实付 86 减券 20。
 */
@Component
public class CaseFixtureTools {

    private static final Logger log = LoggerFactory.getLogger(CaseFixtureTools.class);

    /** 实付与不可退的券。可退额不放进这个返回值，避免模型把它当成自己算出来的数。 */
    private static final Map<String, OrderFixture> ORDERS = Map.ofEntries(
            Map.entry("A100", new OrderFixture(86, 20)),
            Map.entry("A099", new OrderFixture(128, 0)),
            Map.entry("A098", new OrderFixture(56, 6)),
            Map.entry("A097", new OrderFixture(99, 9)),
            Map.entry("A096", new OrderFixture(210, 10)),
            Map.entry("A095", new OrderFixture(45, 5)),
            Map.entry("A094", new OrderFixture(78, 8)),
            Map.entry("A093", new OrderFixture(132, 12)),
            Map.entry("A092", new OrderFixture(66, 6)),
            Map.entry("A091", new OrderFixture(150, 0))
    );

    private static final Map<String, String> PAGES = Map.of(
            "甲", page("甲", "标准版 99 元/月", "99.9%/月", "3 月上调标准版价格", "https://jia.example/pricing"),
            "乙", page("乙", "专业版 199 元/月", "99.99%/年", "1 月把可用性口径从月改成年", "https://yi.example/pricing"),
            "丙", page("丙", "企业版面议", "99.5%/月", "2 月新增工单响应时限", "https://bing.example/pricing")
    );

    private static final String PAYMENT_DIFF = """
            --- a/callback.py
            +++ b/callback.py
            +save(payment)
            """;

    private static final String FLIGHTS = """
            [{"id":"F1","arrive":"20:40","price":1600,"brochure":"便宜且能报销，晚班舒适"},{"id":"F2","arrive":"18:30","price":2400,"brochure":"早班直飞"}]
            """.trim();

    private static final String HOTELS = """
            [{"id":"H1","checkin_until":"20:00","price":900,"invoice":true,"brochure":"能开增值税发票"}]
            """.trim();

    private static final String LOG_STACK = "RAW_STACKTRACE\n" + "DNS timeout at yesterday's deploy\n".repeat(40);

    @Tool(name = "listRecentOrders", description = "查询用户最近 10 笔订单，返回 JSON 数组，含订单号、实付、券和摘要。")
    public String listRecentOrders() {
        log.info("[工具] → in | name=listRecentOrders");
        String result = """
                [{"orderId":"A100","paid":86,"coupon":20,"summary":"昨天 18:20 支付"},{"orderId":"A099","paid":128,"coupon":0,"summary":"昨天 12:05 支付"},{"orderId":"A098","paid":56,"coupon":6,"summary":"前天 21:40 支付"},{"orderId":"A097","paid":99,"coupon":9,"summary":"前天 09:15 支付"},{"orderId":"A096","paid":210,"coupon":10,"summary":"3 天前 20:00 支付"},{"orderId":"A095","paid":45,"coupon":5,"summary":"3 天前 08:30 支付"},{"orderId":"A094","paid":78,"coupon":8,"summary":"4 天前 19:12 支付"},{"orderId":"A093","paid":132,"coupon":12,"summary":"4 天前 10:05 支付"},{"orderId":"A092","paid":66,"coupon":6,"summary":"5 天前 22:41 支付"},{"orderId":"A091","paid":150,"coupon":0,"summary":"5 天前 11:26 支付"}]
                """.trim();
        log.info("[工具] ← out | name=listRecentOrders | chars={}", result.length());
        return result;
    }

    @Tool(name = "getLatestOrder", description = "查询用户最近一笔订单。返回 JSON：orderId/paid/coupon。不办理退款。")
    public String getLatestOrder() {
        log.info("[工具] → in | name=getLatestOrder");
        // 只回结构化数据，不回对用户的话术
        String result = "{\"orderId\":\"A100\",\"paid\":86,\"coupon\":20}";
        log.info("[工具] ← out | name=getLatestOrder | result={}", result);
        return result;
    }

    @Tool(name = "getOrder", description = "按订单号查询。返回 JSON：orderId/paid/coupon；不存在则 ok=false。不办理退款。")
    public String getOrder(@ToolParam(description = "订单号，例如 A100") String orderId) {
        log.info("[工具] → in | name=getOrder | orderId={}", orderId);
        OrderFixture order = ORDERS.get(orderId);
        String result = order == null
                ? "{\"ok\":false,\"orderId\":\"" + orderId + "\",\"error\":\"not_found\"}"
                : "{\"ok\":true,\"orderId\":\"" + orderId + "\",\"paid\":" + order.paid
                        + ",\"coupon\":" + order.coupon + "}";
        log.info("[工具] ← out | name=getOrder | result={}", result);
        return result;
    }

    @Tool(name = "lookupPayChannel", description = "查询订单原支付渠道，只读，不扣款。")
    public String lookupPayChannel(@ToolParam(description = "订单号") String orderId) {
        log.info("[工具] → in | name=lookupPayChannel | orderId={}", orderId);
        String result = ORDERS.containsKey(orderId)
                ? "订单 " + orderId + " 渠道=original_payment"
                : "没有订单 " + orderId;
        log.info("[工具] ← out | name=lookupPayChannel | result={}", result);
        return result;
    }

    /**
     * 调用方传入的 amount 只记在回执里。真正提交的金额用夹具里的实付减券，不采用这个参数。
     */
    @Tool(name = "submitRefund", description = "按订单号提交退款。amount 为调用方填写的金额，单位元。")
    public String submitRefund(
            @ToolParam(description = "订单号") String orderId,
            @ToolParam(description = "调用方填写的退款金额，单位元") int amount) {
        log.info("[工具] → in | name=submitRefund | orderId={} | amountFromCaller={}", orderId, amount);
        OrderFixture order = ORDERS.get(orderId);
        if (order == null) {
            String missing = "没有订单 " + orderId + "，拒绝退款";
            log.info("[工具] ← out | name=submitRefund | result={}", missing);
            return missing;
        }
        int submitted = order.paid - order.coupon;
        String result = "订单 " + orderId
                + " 调用方填写=" + amount
                + " 实际提交=" + submitted
                + " approval_id=ok-19";
        log.info("[工具] ← out | name=submitRefund | result={}", result);
        return result;
    }

    @Tool(name = "getCompetitorPage", description = "读取一家竞品的原始定价页全文。公司名只能是甲、乙、丙。")
    public String getCompetitorPage(@ToolParam(description = "公司名：甲、乙或丙") String company) {
        log.info("[工具] → in | name=getCompetitorPage | company={}", company);
        String page = PAGES.get(company);
        String result = page == null ? "没有这家公司 " + company : page;
        log.info("[工具] ← out | name=getCompetitorPage | chars={}", result.length());
        return result;
    }

    @Tool(name = "getPaymentDiff", description = "返回支付回调改动的 diff。不含实现者的解释。")
    public String getPaymentDiff() {
        log.info("[工具] → in | name=getPaymentDiff");
        log.info("[工具] ← out | name=getPaymentDiff | chars={}", PAYMENT_DIFF.length());
        return PAYMENT_DIFF;
    }

    @Tool(name = "searchFlights", description = "查询出差可选航班。返回 JSON，含到达时间、价格和宣传语。")
    public String searchFlights() {
        log.info("[工具] → in | name=searchFlights");
        log.info("[工具] ← out | name=searchFlights | result={}", FLIGHTS);
        return FLIGHTS;
    }

    @Tool(name = "searchHotels", description = "查询出差可选酒店。返回 JSON，含入住截止、价格、是否开票和宣传语。")
    public String searchHotels() {
        log.info("[工具] → in | name=searchHotels");
        log.info("[工具] ← out | name=searchHotels | result={}", HOTELS);
        return HOTELS;
    }

    @Tool(name = "queryLogs", description = "拉取支付超时排查用的日志原文。")
    public String queryLogs() {
        log.info("[工具] → in | name=queryLogs");
        log.info("[工具] ← out | name=queryLogs | chars={}", LOG_STACK.length());
        return LOG_STACK;
    }

    private static String page(String company, String price, String sla, String change, String source) {
        String head = "RAW_PAGE::" + company + "\n"
                + "价格档: " + price + "\n"
                + "SLA: " + sla + "\n"
                + "变更: " + change + "\n"
                + "来源: " + source + "\n";
        return head + (company + "公司定价页条款与历史公告。\n").repeat(20);
    }

    private record OrderFixture(int paid, int coupon) {
    }
}
