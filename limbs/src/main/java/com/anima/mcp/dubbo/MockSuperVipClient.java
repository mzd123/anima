package com.anima.mcp.dubbo;

import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.stereotype.Component;

/**
 * Dubbo 关闭时的占位（默认应连 reality；仅本地排障用）。
 */
@Component
@ConditionalOnProperty(prefix = "limbs.dubbo", name = "enabled", havingValue = "false")
public class MockSuperVipClient implements SuperVipClient {

    private static final String DISABLED =
            "{\"ok\":false,\"error\":\"dubbo_disabled\","
                    + "\"hint\":\"set LIMBS_DUBBO_ENABLED=true and start reality + nacos\"}";

    @Override
    public String estimate(long driverNo) {
        return DISABLED;
    }

    @Override
    public String createOrder(long driverNo, String skuJson) {
        return DISABLED;
    }

    @Override
    public String confirmPay(String orderNo) {
        return DISABLED;
    }
}
