package com.anima.mcp.tools;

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
 * REST 兜底：人工 curl / 排障用。brain 主链路已走 MCP Streamable HTTP（{@code POST /mcp}）。
 * <p>
 * <ul>
 *   <li>{@code GET  /api/tools} —— 工具列表</li>
 *   <li>{@code POST /api/tools/{name}} —— 执行工具</li>
 * </ul>
 * 业务实现委托给各 Tools 组件；本 Controller 不重复打日志。
 */
@RestController
@RequestMapping("/api/tools")
public class ToolRestController {

    private final KnowledgeTools knowledgeTools;
    private final CaseFixtureTools caseFixtureTools;
    private final WorkplaceRepairTools workplaceRepairTools;
    private final ProductPurchaseTools productPurchaseTools;
    private final TripAppealTools tripAppealTools;
    private final RideHailTools rideHailTools;
    private final ObjectMapper objectMapper;

    public ToolRestController(
            KnowledgeTools knowledgeTools,
            CaseFixtureTools caseFixtureTools,
            WorkplaceRepairTools workplaceRepairTools,
            ProductPurchaseTools productPurchaseTools,
            TripAppealTools tripAppealTools,
            RideHailTools rideHailTools,
            ObjectMapper objectMapper) {
        this.knowledgeTools = knowledgeTools;
        this.caseFixtureTools = caseFixtureTools;
        this.workplaceRepairTools = workplaceRepairTools;
        this.productPurchaseTools = productPurchaseTools;
        this.tripAppealTools = tripAppealTools;
        this.rideHailTools = rideHailTools;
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
                        tool("assignEngineer", "按报修单派工。返回工程师工号。"),
                        tool("estimateProduct", "超级版预估。必传 driverNo。返回 skus（含 applyOrderToken）。"),
                        tool("createProductOrder", "超级版下单。传 driverNo + skuJson（预估单项）。"),
                        tool("confirmProductPay", "超级版支付。传下单返回的 orderId。"),
                        tool("submitTripAppeal", "发起行程判责申诉。必传 driverNo。立刻返回 taskId。"),
                        tool("getAsyncTask", "查询异步任务进度。传 taskId。只读，立刻返回。"),
                        tool("searchRidePoi", "搜索打车地点。传 keyword。"),
                        tool("estimateRide", "打车预估。传 passengerNo、originPoiId、destPoiId。"),
                        tool("createRideOrder", "确认后创建打车订单。传 passengerNo、estimateToken、vehicleType。"),
                        tool("queryRideOrder", "查询打车订单。传 passengerNo，orderId 可空。"),
                        tool("cancelRideOrder", "取消打车订单。传 passengerNo、orderId，confirm 可选。")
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
            case "estimateProduct" -> productPurchaseTools.estimateProduct(
                    text(node, "spuType"), longOrNull(node, "driverNo"));
            case "createProductOrder" -> productPurchaseTools.createProductOrder(
                    longOrNull(node, "driverNo"),
                    skuJsonBody(node),
                    text(node, "skuId"));
            case "confirmProductPay" -> productPurchaseTools.confirmProductPay(text(node, "orderId"));
            case "submitTripAppeal" -> tripAppealTools.submitTripAppeal(
                    longOrNull(node, "driverNo"),
                    text(node, "userid"),
                    text(node, "tripId"),
                    text(node, "reason"));
            case "getAsyncTask" -> tripAppealTools.getAsyncTask(text(node, "taskId"));
            case "searchRidePoi" -> rideHailTools.searchRidePoi(text(node, "keyword"));
            case "estimateRide" -> rideHailTools.estimateRide(
                    longOrNull(node, "passengerNo"), text(node, "originPoiId"), text(node, "destPoiId"));
            case "createRideOrder" -> rideHailTools.createRideOrder(
                    longOrNull(node, "passengerNo"), text(node, "estimateToken"), text(node, "vehicleType"));
            case "queryRideOrder" -> rideHailTools.queryRideOrder(
                    longOrNull(node, "passengerNo"), text(node, "orderId"));
            case "cancelRideOrder" -> rideHailTools.cancelRideOrder(
                    longOrNull(node, "passengerNo"), text(node, "orderId"), boolOrNull(node, "confirm"));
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

    private static Boolean boolOrNull(JsonNode node, String field) {
        if (node == null || !node.has(field) || node.get(field).isNull()) {
            return null;
        }
        JsonNode v = node.get(field);
        if (v.isBoolean()) {
            return v.asBoolean();
        }
        String raw = v.asText("").trim();
        if (raw.isEmpty()) {
            return null;
        }
        return "true".equalsIgnoreCase(raw) || "1".equals(raw);
    }

    private static Long longOrNull(JsonNode node, String field) {
        if (node == null || !node.has(field) || node.get(field).isNull()) {
            return null;
        }
        JsonNode v = node.get(field);
        if (v.isNumber()) {
            return v.asLong();
        }
        String raw = v.asText("").trim();
        if (raw.isEmpty()) {
            return null;
        }
        try {
            return Long.parseLong(raw);
        } catch (NumberFormatException e) {
            return null;
        }
    }

    /** skuJson 字段；若传了 sku 对象则序列化。 */
    private String skuJsonBody(JsonNode node) {
        if (node == null) {
            return "";
        }
        if (node.has("skuJson") && !node.get("skuJson").isNull()) {
            JsonNode j = node.get("skuJson");
            if (j.isTextual()) {
                return j.asText("");
            }
            try {
                return objectMapper.writeValueAsString(j);
            } catch (Exception e) {
                return "";
            }
        }
        if (node.has("sku") && node.get("sku").isObject()) {
            try {
                return objectMapper.writeValueAsString(node.get("sku"));
            } catch (Exception e) {
                return "";
            }
        }
        return "";
    }
}
