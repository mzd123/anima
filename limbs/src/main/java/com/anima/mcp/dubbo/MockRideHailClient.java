package com.anima.mcp.dubbo;

import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.stereotype.Component;

@Component
@ConditionalOnProperty(prefix = "limbs.dubbo", name = "enabled", havingValue = "false")
public class MockRideHailClient implements RideHailClient {

    private static final String DISABLED =
            "{\"ok\":false,\"error\":\"dubbo_disabled\","
                    + "\"hint\":\"set LIMBS_DUBBO_ENABLED=true and start reality + nacos\"}";

    @Override
    public String searchPoi(String keyword) { return DISABLED; }

    @Override
    public String estimate(long passengerNo, String originPoiId, String destPoiId) { return DISABLED; }

    @Override
    public String createOrder(long passengerNo, String estimateToken, String vehicleType) { return DISABLED; }

    @Override
    public String queryOrder(long passengerNo, String orderId) { return DISABLED; }

    @Override
    public String findActiveOrder(long passengerNo) { return DISABLED; }

    @Override
    public String cancelOrder(long passengerNo, String orderId, boolean confirm) { return DISABLED; }
}
