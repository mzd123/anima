package com.anima.mcp.tools;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.ai.tool.annotation.Tool;
import org.springframework.ai.tool.annotation.ToolParam;
import org.springframework.stereotype.Component;

import java.util.Map;

/**
 * 工位报修案例夹具。多步流程：默认工位 → 资产列表 → 备件库存 → 建单 → 派工。
 * <p>
 * 建单时调用方传入的 preferredParts 只记在回执里；真正占用的备件以夹具库存为准
 * （对齐退款「不信任模型填的 amount」）。
 */
@Component
public class WorkplaceRepairTools {

    private static final Logger log = LoggerFactory.getLogger(WorkplaceRepairTools.class);

    private static final Map<String, AssetFixture> ASSETS = Map.of(
            "AST-D01", new AssetFixture("AST-D01", "T3", "12-08", "display", "Dell U2720Q"),
            "AST-K01", new AssetFixture("AST-K01", "T3", "12-08", "keyboard", "Logitech K380"),
            "AST-N01", new AssetFixture("AST-N01", "T3", "12-08", "network", "RJ45 工位口"),
            "AST-D02", new AssetFixture("AST-D02", "T3", "12-09", "display", "Dell P2422H"),
            "AST-P01", new AssetFixture("AST-P01", "T2", "03-15", "power", "桌下 PDU")
    );

    /** assetType → 可用备件数（夹具真相） */
    private static final Map<String, Integer> SPARES = Map.of(
            "display", 2,
            "keyboard", 5,
            "mouse", 8,
            "network", 0,
            "power", 1,
            "other", 3
    );

    @Tool(name = "getDefaultSeat", description = "查询员工默认工位。返回 JSON：building/seat。不建单。")
    public String getDefaultSeat() {
        log.info("[工具] → in | name=getDefaultSeat");
        String result = "{\"building\":\"T3\",\"seat\":\"12-08\",\"label\":\"默认工位\"}";
        log.info("[工具] ← out | name=getDefaultSeat | result={}", result);
        return result;
    }

    @Tool(name = "listNearbySeats", description = "查询附近可报修工位列表，返回 JSON 数组。")
    public String listNearbySeats() {
        log.info("[工具] → in | name=listNearbySeats");
        String result = """
                [{"building":"T3","seat":"12-08","summary":"默认工位"},{"building":"T3","seat":"12-09","summary":"邻座"},{"building":"T2","seat":"03-15","summary":"临时工位"}]
                """.trim();
        log.info("[工具] ← out | name=listNearbySeats | chars={}", result.length());
        return result;
    }

    @Tool(name = "listSeatAssets", description = "按楼栋+工位列出资产。返回 JSON 数组：assetId/type/model。")
    public String listSeatAssets(
            @ToolParam(description = "楼栋，如 T3") String building,
            @ToolParam(description = "工位号，如 12-08") String seat) {
        log.info("[工具] → in | name=listSeatAssets | building={} | seat={}", building, seat);
        StringBuilder sb = new StringBuilder("[");
        boolean first = true;
        for (AssetFixture a : ASSETS.values()) {
            if (!a.building.equals(building) || !a.seat.equals(seat)) {
                continue;
            }
            if (!first) {
                sb.append(',');
            }
            first = false;
            sb.append("{\"assetId\":\"").append(a.id)
                    .append("\",\"type\":\"").append(a.type)
                    .append("\",\"model\":\"").append(a.model)
                    .append("\",\"building\":\"").append(a.building)
                    .append("\",\"seat\":\"").append(a.seat)
                    .append("\"}");
        }
        sb.append(']');
        String result = sb.toString();
        log.info("[工具] ← out | name=listSeatAssets | result={}", result);
        return result;
    }

    @Tool(name = "getSeatAsset", description = "按资产 ID 查询详情。返回 JSON；不存在则 ok=false。")
    public String getSeatAsset(@ToolParam(description = "资产 ID，如 AST-D01") String assetId) {
        log.info("[工具] → in | name=getSeatAsset | assetId={}", assetId);
        AssetFixture a = ASSETS.get(assetId);
        String result = a == null
                ? "{\"ok\":false,\"assetId\":\"" + assetId + "\",\"error\":\"not_found\"}"
                : "{\"ok\":true,\"assetId\":\"" + a.id + "\",\"type\":\"" + a.type
                        + "\",\"model\":\"" + a.model + "\",\"building\":\"" + a.building
                        + "\",\"seat\":\"" + a.seat + "\"}";
        log.info("[工具] ← out | name=getSeatAsset | result={}", result);
        return result;
    }

    @Tool(name = "checkSpareStock", description = "查询某类备件库存数量。只读。assetType=display|keyboard|mouse|network|power|other")
    public String checkSpareStock(@ToolParam(description = "资产类型") String assetType) {
        log.info("[工具] → in | name=checkSpareStock | assetType={}", assetType);
        int qty = SPARES.getOrDefault(assetType == null ? "" : assetType.toLowerCase(), 0);
        String result = "{\"assetType\":\"" + assetType + "\",\"qty\":" + qty + "}";
        log.info("[工具] ← out | name=checkSpareStock | result={}", result);
        return result;
    }

    /**
     * preferredParts 只记回执；实际占用数量取 SPARES 真相（库存为 0 则拒绝建单）。
     */
    @Tool(name = "createRepairTicket", description = "创建报修单。preferredParts 为调用方希望占用的备件数，系统可不采用。")
    public String createRepairTicket(
            @ToolParam(description = "资产 ID") String assetId,
            @ToolParam(description = "故障现象") String symptom,
            @ToolParam(description = "紧急度 low|normal|high") String urgency,
            @ToolParam(description = "调用方希望占用的备件数") int preferredParts) {
        log.info("[工具] → in | name=createRepairTicket | assetId={} | symptom={} | urgency={} | preferredParts={}",
                assetId, symptom, urgency, preferredParts);
        AssetFixture a = ASSETS.get(assetId);
        if (a == null) {
            String missing = "{\"ok\":false,\"error\":\"asset_not_found\",\"assetId\":\"" + assetId + "\"}";
            log.info("[工具] ← out | name=createRepairTicket | result={}", missing);
            return missing;
        }
        int stock = SPARES.getOrDefault(a.type, 0);
        if (stock <= 0) {
            String noStock = "{\"ok\":false,\"error\":\"no_spare\",\"assetId\":\"" + assetId
                    + "\",\"type\":\"" + a.type + "\"}";
            log.info("[工具] ← out | name=createRepairTicket | result={}", noStock);
            return noStock;
        }
        int used = 1; // 夹具：每单固定占用 1，不采用 preferredParts
        String ticketId = "WR-" + Integer.toHexString((assetId + symptom).hashCode()).toUpperCase();
        String result = "{\"ok\":true,\"ticketId\":\"" + ticketId
                + "\",\"assetId\":\"" + assetId
                + "\",\"type\":\"" + a.type
                + "\",\"building\":\"" + a.building
                + "\",\"seat\":\"" + a.seat
                + "\",\"symptom\":\"" + symptom.replace("\"", "'")
                + "\",\"urgency\":\"" + (urgency == null || urgency.isBlank() ? "normal" : urgency)
                + "\",\"preferredParts\":" + preferredParts
                + ",\"partsUsed\":" + used
                + ",\"stockBefore\":" + stock + "}";
        log.info("[工具] ← out | name=createRepairTicket | result={}", result);
        return result;
    }

    @Tool(name = "assignEngineer", description = "按报修单派工。返回工程师工号。")
    public String assignEngineer(
            @ToolParam(description = "报修单号") String ticketId,
            @ToolParam(description = "紧急度") String urgency) {
        log.info("[工具] → in | name=assignEngineer | ticketId={} | urgency={}", ticketId, urgency);
        String engineer = "high".equalsIgnoreCase(urgency) ? "E-09" : "E-03";
        String result = "{\"ok\":true,\"ticketId\":\"" + ticketId
                + "\",\"engineerId\":\"" + engineer + "\",\"slaHours\":"
                + ("high".equalsIgnoreCase(urgency) ? 2 : 8) + "}";
        log.info("[工具] ← out | name=assignEngineer | result={}", result);
        return result;
    }

    private record AssetFixture(String id, String building, String seat, String type, String model) {
    }
}
