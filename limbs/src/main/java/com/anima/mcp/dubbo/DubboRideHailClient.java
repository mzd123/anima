package com.anima.mcp.dubbo;

import com.anima.reality.api.RideHailService;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.stereotype.Component;

@Component
@ConditionalOnProperty(prefix = "limbs.dubbo", name = "enabled", havingValue = "true", matchIfMissing = true)
public class DubboRideHailClient implements RideHailClient {

    private static final Logger log = LoggerFactory.getLogger(DubboRideHailClient.class);

    private final RideHailService rideHailService;
    private final ObjectMapper objectMapper;

    public DubboRideHailClient(RideHailService rideHailService, ObjectMapper objectMapper) {
        this.rideHailService = rideHailService;
        this.objectMapper = objectMapper;
    }

    @Override
    public String searchPoi(String keyword) {
        log.info("[Dubbo] → reality.searchPoi | keyword={}", keyword);
        return toJson(rideHailService.searchPoi(keyword));
    }

    @Override
    public String estimate(long passengerNo, String originPoiId, String destPoiId) {
        log.info("[Dubbo] → reality.rideEstimate | passengerNo={}", passengerNo);
        return toJson(rideHailService.estimate(passengerNo, originPoiId, destPoiId));
    }

    @Override
    public String createOrder(long passengerNo, String estimateToken, String vehicleType) {
        log.info("[Dubbo] → reality.rideCreate | passengerNo={}", passengerNo);
        return toJson(rideHailService.createOrder(passengerNo, estimateToken, vehicleType));
    }

    @Override
    public String queryOrder(long passengerNo, String orderId) {
        log.info("[Dubbo] → reality.rideQuery | passengerNo={} | orderId={}", passengerNo, orderId);
        return toJson(rideHailService.queryOrder(passengerNo, orderId));
    }

    @Override
    public String findActiveOrder(long passengerNo) {
        return toJson(rideHailService.findActiveOrder(passengerNo));
    }

    @Override
    public String cancelOrder(long passengerNo, String orderId, boolean confirm) {
        log.info("[Dubbo] → reality.rideCancel | passengerNo={} | orderId={}", passengerNo, orderId);
        return toJson(rideHailService.cancelOrder(passengerNo, orderId, confirm));
    }

    private String toJson(Object value) {
        try {
            return objectMapper.writeValueAsString(value);
        } catch (Exception e) {
            return "{\"ok\":false,\"error\":\"serialize_failed\",\"message\":\""
                    + String.valueOf(e.getMessage()).replace("\"", "'") + "\"}";
        }
    }
}
