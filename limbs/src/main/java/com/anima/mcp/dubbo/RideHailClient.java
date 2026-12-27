package com.anima.mcp.dubbo;

public interface RideHailClient {
    String searchPoi(String keyword);

    String estimate(long passengerNo, String originPoiId, String destPoiId);

    String createOrder(long passengerNo, String estimateToken, String vehicleType);

    String queryOrder(long passengerNo, String orderId);

    String findActiveOrder(long passengerNo);

    String cancelOrder(long passengerNo, String orderId, boolean confirm);
}
