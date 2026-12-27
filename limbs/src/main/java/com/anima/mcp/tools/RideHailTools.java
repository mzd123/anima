package com.anima.mcp.tools;

import com.anima.mcp.dubbo.DubboProperties;
import com.anima.mcp.dubbo.RideHailClient;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.ai.tool.annotation.Tool;
import org.springframework.ai.tool.annotation.ToolParam;
import org.springframework.stereotype.Component;

@Component
public class RideHailTools {

    private static final Logger log = LoggerFactory.getLogger(RideHailTools.class);

    private final RideHailClient rideHailClient;
    private final DubboProperties dubboProperties;

    public RideHailTools(RideHailClient rideHailClient, DubboProperties dubboProperties) {
        this.rideHailClient = rideHailClient;
        this.dubboProperties = dubboProperties;
    }

    @Tool(name = "searchRidePoi", description = "按关键词搜索打车地点。返回 pois。")
    public String searchRidePoi(@ToolParam(description = "地点关键词") String keyword) {
        return call("searchRidePoi", () -> rideHailClient.searchPoi(keyword));
    }

    @Tool(name = "estimateRide", description = "打车预估。需 passengerNo、originPoiId、destPoiId。返回 estimateToken 与 vehicles。")
    public String estimateRide(
            @ToolParam(description = "乘客编号") Long passengerNo,
            @ToolParam(description = "起点 POI") String originPoiId,
            @ToolParam(description = "终点 POI") String destPoiId) {
        if (passengerNo == null || passengerNo <= 0) {
            return "{\"ok\":false,\"error\":\"passenger_required\"}";
        }
        return call("estimateRide", () -> rideHailClient.estimate(passengerNo, originPoiId, destPoiId));
    }

    @Tool(name = "createRideOrder", description = "确认后创建打车订单。需 passengerNo、estimateToken、vehicleType。")
    public String createRideOrder(
            @ToolParam(description = "乘客编号") Long passengerNo,
            @ToolParam(description = "预估凭证") String estimateToken,
            @ToolParam(description = "车型编码或名称") String vehicleType) {
        if (passengerNo == null || passengerNo <= 0) {
            return "{\"ok\":false,\"error\":\"passenger_required\"}";
        }
        return call("createRideOrder", () -> rideHailClient.createOrder(passengerNo, estimateToken, vehicleType));
    }

    @Tool(name = "queryRideOrder", description = "查询打车订单状态。orderId 为空时查当前进行中订单。")
    public String queryRideOrder(
            @ToolParam(description = "乘客编号") Long passengerNo,
            @ToolParam(description = "订单号，可空", required = false) String orderId) {
        if (passengerNo == null || passengerNo <= 0) {
            return "{\"ok\":false,\"error\":\"passenger_required\"}";
        }
        if (orderId == null || orderId.isBlank()) {
            return call("queryRideOrder", () -> rideHailClient.findActiveOrder(passengerNo));
        }
        return call("queryRideOrder", () -> rideHailClient.queryOrder(passengerNo, orderId));
    }

    @Tool(name = "cancelRideOrder", description = "取消打车订单。司机接单后首次调用可能要求确认取消费。")
    public String cancelRideOrder(
            @ToolParam(description = "乘客编号") Long passengerNo,
            @ToolParam(description = "订单号") String orderId,
            @ToolParam(description = "是否已确认取消费", required = false) Boolean confirm) {
        if (passengerNo == null || passengerNo <= 0) {
            return "{\"ok\":false,\"error\":\"passenger_required\"}";
        }
        boolean ok = confirm != null && confirm;
        return call("cancelRideOrder", () -> rideHailClient.cancelOrder(passengerNo, orderId, ok));
    }

    private String call(String name, Call call) {
        log.info("[工具] → in | name={}", name);
        if (!dubboProperties.isEnabled()) {
            String result = "{\"ok\":false,\"error\":\"dubbo_disabled\"}";
            log.info("[工具] ← out | name={} | result={}", name, result);
            return result;
        }
        String result = call.run();
        log.info("[工具] ← out | name={} | result={}", name, result);
        return result;
    }

    @FunctionalInterface
    private interface Call {
        String run();
    }
}
