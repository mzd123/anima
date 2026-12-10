package com.dawn.mcp.dubbo;

import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.stereotype.Component;

/**
 * Dubbo 未启用时的占位：超级版必须连真接口，不再提供夹具目录。
 */
@Component
@ConditionalOnProperty(prefix = "limbs.dubbo", name = "enabled", havingValue = "false", matchIfMissing = true)
public class MockSuperVipClient implements SuperVipClient {

    private static final String DISABLED =
            "{\"ok\":false,\"error\":\"dubbo_disabled\","
                    + "\"hint\":\"set LIMBS_DUBBO_ENABLED=true in limbs/.env\"}";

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
