package com.anima.mcp.dubbo;

import com.anima.reality.api.AppealService;
import com.anima.reality.api.dto.AsyncTaskResult;
import com.anima.reality.api.dto.SubmitAppealResult;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.stereotype.Component;

/**
 * 经 Dubbo 调用 reality {@link AppealService}，出参序列化为 MCP JSON。
 */
@Component
@ConditionalOnProperty(prefix = "limbs.dubbo", name = "enabled", havingValue = "true", matchIfMissing = true)
public class DubboAppealClient implements AppealClient {

    private static final Logger log = LoggerFactory.getLogger(DubboAppealClient.class);

    private final AppealService appealService;
    private final ObjectMapper objectMapper;

    public DubboAppealClient(AppealService appealService, ObjectMapper objectMapper) {
        this.appealService = appealService;
        this.objectMapper = objectMapper;
    }

    @Override
    public String submitTripAppeal(long driverNo, String userid, String tripId, String reason) {
        log.info("[Dubbo] → reality.submitTripAppeal | driverNo={} | tripId={}", driverNo, tripId);
        SubmitAppealResult result = appealService.submitTripAppeal(driverNo, userid, tripId, reason);
        String json = toJson(result);
        log.info("[Dubbo] ← reality.submitTripAppeal | driverNo={} | len={}", driverNo, json.length());
        return json;
    }

    @Override
    public String getTask(String taskId) {
        log.info("[Dubbo] → reality.getTask | taskId={}", taskId);
        AsyncTaskResult result = appealService.getTask(taskId);
        String json = toJson(result);
        log.info("[Dubbo] ← reality.getTask | taskId={} | status={}", taskId, result == null ? "" : result.getStatus());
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
