package com.anima.mcp.dubbo;

import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.stereotype.Component;

/**
 * Dubbo 关闭时的占位。
 */
@Component
@ConditionalOnProperty(prefix = "limbs.dubbo", name = "enabled", havingValue = "false")
public class MockAppealClient implements AppealClient {

    private static final String DISABLED =
            "{\"ok\":false,\"error\":\"dubbo_disabled\","
                    + "\"hint\":\"set LIMBS_DUBBO_ENABLED=true and start reality + nacos\"}";

    @Override
    public String submitTripAppeal(long driverNo, String userid, String tripId, String reason) {
        return DISABLED;
    }

    @Override
    public String getTask(String taskId) {
        return DISABLED;
    }
}
