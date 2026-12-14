package com.anima.mcp.dubbo;

import com.anima.reality.api.SuperVipService;
import com.anima.reality.api.dto.ConfirmPayResult;
import com.anima.reality.api.dto.CreateOrderRequest;
import com.anima.reality.api.dto.CreateOrderResult;
import com.anima.reality.api.dto.EstimateResult;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.autoconfigure.condition.ConditionalOnBean;
import org.springframework.stereotype.Component;

/**
 * 经 Dubbo 调用 reality {@link SuperVipService}，出参序列化为 MCP JSON。
 */
@Component
@ConditionalOnBean(SuperVipService.class)
public class DubboSuperVipClient implements SuperVipClient {

    private static final Logger log = LoggerFactory.getLogger(DubboSuperVipClient.class);

    private final SuperVipService superVipService;
    private final ObjectMapper objectMapper;

    public DubboSuperVipClient(SuperVipService superVipService, ObjectMapper objectMapper) {
        this.superVipService = superVipService;
        this.objectMapper = objectMapper;
    }

    @Override
    public String estimate(long driverNo) {
        log.info("[Dubbo] → reality.estimate | driverNo={}", driverNo);
        EstimateResult result = superVipService.estimate(driverNo);
        String json = toJson(result);
        log.info("[Dubbo] ← reality.estimate | driverNo={} | len={}", driverNo, json.length());
        return json;
    }

    @Override
    public String createOrder(long driverNo, String skuJson) {
        log.info("[Dubbo] → reality.createOrder | driverNo={}", driverNo);
        try {
            CreateOrderRequest request = objectMapper.readValue(
                    skuJson == null || skuJson.isBlank() ? "{}" : skuJson,
                    CreateOrderRequest.class);
            CreateOrderResult result = superVipService.createOrder(driverNo, request);
            String json = toJson(result);
            log.info("[Dubbo] ← reality.createOrder | driverNo={} | len={}", driverNo, json.length());
            return json;
        } catch (Exception e) {
            log.warn("[Dubbo] createOrder parse/call failed | driverNo={} | err={}", driverNo, e.toString());
            return "{\"ok\":false,\"error\":\"bad_sku_json\",\"message\":\""
                    + escape(e.getMessage()) + "\",\"driverNo\":" + driverNo + "}";
        }
    }

    @Override
    public String confirmPay(String orderNo) {
        log.info("[Dubbo] → reality.confirmPay | orderNo={}", orderNo);
        ConfirmPayResult result = superVipService.confirmPay(orderNo);
        String json = toJson(result);
        log.info("[Dubbo] ← reality.confirmPay | orderNo={} | len={}", orderNo, json.length());
        return json;
    }

    private String toJson(Object value) {
        try {
            return objectMapper.writeValueAsString(value);
        } catch (Exception e) {
            return "{\"ok\":false,\"error\":\"serialize_failed\",\"message\":\""
                    + escape(e.getMessage()) + "\"}";
        }
    }

    private static String escape(String message) {
        if (message == null) {
            return "";
        }
        return message.replace("\\", "\\\\").replace("\"", "\\\"");
    }
}
