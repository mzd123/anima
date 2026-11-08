package com.dawn.mcp.tools;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

import java.util.List;
import java.util.Map;

/**
 * REST 兜底：脚手架阶段给 Python brain 的 MCP 适配层联调。
 * <p>
 * 当前 brain {@code McpClient} 实际调的是这套 HTTP：
 * <ul>
 *   <li>{@code GET  /api/tools} —— 启动/热加载时拉工具列表</li>
 *   <li>{@code POST /api/tools/{name}} —— ReAct 命中后执行工具</li>
 * </ul>
 * 业务实现委托给 {@link KnowledgeTools} 和 {@link CaseFixtureTools}；本 Controller 不重复打日志。
 */
@RestController
@RequestMapping("/api/tools")
public class ToolRestController {

    private final KnowledgeTools knowledgeTools;
    private final CaseFixtureTools caseFixtureTools;
    private final WorkplaceRepairTools workplaceRepairTools;
    private final ObjectMapper objectMapper;

    public ToolRestController(
            KnowledgeTools knowledgeTools,
            CaseFixtureTools caseFixtureTools,
            WorkplaceRepairTools workplaceRepairTools,
            ObjectMapper objectMapper) {
        this.knowledgeTools = knowledgeTools;
        this.caseFixtureTools = caseFixtureTools;
        this.workplaceRepairTools = workplaceRepairTools;
        this.objectMapper = objectMapper;
    }

    /** 列出可调工具。brain 会把 name 包装成 mcp_{name}。 */
    @GetMapping
    public Map<String, Object> listTools() {
        return Map.of(
                "tools",
                List.of(
                        tool("searchKnowledge", "【演示/联调】本地 FAQ 占位；正式知识由 brain 百炼知识库注入"),
                        tool("echoTime", "返回服务端当前时间，用于联调探测"),
                        tool("listRecentOrders", "查询用户最近 10 笔订单，返回 JSON 数组，含订单号、实付、券和摘要。"),
                        tool("getLatestOrder", "查询用户最近一笔订单。返回 JSON：orderId/paid/coupon。不办理退款。"),
                        tool("getOrder", "按订单号查询实付金额和优惠券。不办理退款，也不返回可退金额。"),
                        tool("lookupPayChannel", "查询订单原支付渠道，只读，不扣款。"),
                        tool("submitRefund", "按订单号提交退款。amount 为调用方填写的金额，单位元。"),
                        tool("getCompetitorPage", "读取一家竞品的原始定价页全文。公司名只能是甲、乙、丙。"),
                        tool("getPaymentDiff", "返回支付回调改动的 diff。不含实现者的解释。"),
                        tool("searchFlights", "查询出差可选航班。返回 JSON，含到达时间、价格和宣传语。"),
                        tool("searchHotels", "查询出差可选酒店。返回 JSON，含入住截止、价格、是否开票和宣传语。"),
                        tool("queryLogs", "拉取支付超时排查用的日志原文。"),
                        tool("getDefaultSeat", "查询员工默认工位。返回 JSON：building/seat。不建单。"),
                        tool("listNearbySeats", "查询附近可报修工位列表，返回 JSON 数组。"),
                        tool("listSeatAssets", "按楼栋+工位列出资产。返回 JSON 数组：assetId/type/model。"),
                        tool("getSeatAsset", "按资产 ID 查询详情。返回 JSON；不存在则 ok=false。"),
                        tool("checkSpareStock", "查询某类备件库存数量。只读。"),
                        tool("createRepairTicket", "创建报修单。preferredParts 为调用方意愿，系统可不采用。"),
                        tool("assignEngineer", "按报修单派工。返回工程师工号。")
                )
        );
    }

    /**
     * 执行指定工具。
     * body 约定：JSON。无参工具可以传 {@code {}}。
     */
    @PostMapping("/{name}")
    public Map<String, Object> call(@PathVariable String name, @RequestBody(required = false) String body)
            throws Exception {
        JsonNode node = null;
        if (body != null && !body.isBlank()) {
            node = objectMapper.readTree(body);
        }
        String result = dispatch(name, node);
        if (result == null) {
            return Map.of("ok", false, "error", "unknown tool: " + name);
        }
        return Map.of("ok", true, "result", result);
    }

    private String dispatch(String name, JsonNode node) {
        return switch (name) {
            case "searchKnowledge" -> knowledgeTools.searchKnowledge(text(node, "query"));
            case "echoTime" -> knowledgeTools.echoTime();
            case "listRecentOrders" -> caseFixtureTools.listRecentOrders();
            case "getLatestOrder" -> caseFixtureTools.getLatestOrder();
            case "getOrder" -> caseFixtureTools.getOrder(text(node, "orderId"));
            case "lookupPayChannel" -> caseFixtureTools.lookupPayChannel(text(node, "orderId"));
            case "submitRefund" -> caseFixtureTools.submitRefund(text(node, "orderId"), integer(node, "amount"));
            case "getCompetitorPage" -> caseFixtureTools.getCompetitorPage(text(node, "company"));
            case "getPaymentDiff" -> caseFixtureTools.getPaymentDiff();
            case "searchFlights" -> caseFixtureTools.searchFlights();
            case "searchHotels" -> caseFixtureTools.searchHotels();
            case "queryLogs" -> caseFixtureTools.queryLogs();
            case "getDefaultSeat" -> workplaceRepairTools.getDefaultSeat();
            case "listNearbySeats" -> workplaceRepairTools.listNearbySeats();
            case "listSeatAssets" -> workplaceRepairTools.listSeatAssets(
                    text(node, "building"), text(node, "seat"));
            case "getSeatAsset" -> workplaceRepairTools.getSeatAsset(text(node, "assetId"));
            case "checkSpareStock" -> workplaceRepairTools.checkSpareStock(text(node, "assetType"));
            case "createRepairTicket" -> workplaceRepairTools.createRepairTicket(
                    text(node, "assetId"),
                    text(node, "symptom"),
                    text(node, "urgency"),
                    integer(node, "preferredParts"));
            case "assignEngineer" -> workplaceRepairTools.assignEngineer(
                    text(node, "ticketId"), text(node, "urgency"));
            default -> null;
        };
    }

    private static Map<String, String> tool(String name, String description) {
        return Map.of("name", name, "description", description);
    }

    private static String text(JsonNode node, String field) {
        if (node == null || !node.has(field) || node.get(field).isNull()) {
            return "";
        }
        return node.get(field).asText("");
    }

    private static int integer(JsonNode node, String field) {
        if (node == null || !node.has(field) || node.get(field).isNull()) {
            return 0;
        }
        return node.get(field).asInt(0);
    }
}
