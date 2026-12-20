package com.anima.mcp.tools;

import com.anima.mcp.dubbo.AppealClient;
import com.anima.mcp.dubbo.DubboProperties;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.ai.tool.annotation.Tool;
import org.springframework.ai.tool.annotation.ToolParam;
import org.springframework.stereotype.Component;

/**
 * 行程判责申诉 MCP：只做短调用代理，审核在 reality 后台执行。
 */
@Component
public class TripAppealTools {

    private static final Logger log = LoggerFactory.getLogger(TripAppealTools.class);

    private final AppealClient appealClient;
    private final DubboProperties dubboProperties;

    public TripAppealTools(AppealClient appealClient, DubboProperties dubboProperties) {
        this.appealClient = appealClient;
        this.dubboProperties = dubboProperties;
    }

    @Tool(
            name = "submitTripAppeal",
            description = "发起行程判责申诉。需 driverNo。tripId 可空（空则取最近可申诉行程）。立刻返回 taskId，审核在后台进行。")
    public String submitTripAppeal(
            @ToolParam(description = "司机编号，必填") Long driverNo,
            @ToolParam(description = "对话用户 UUID", required = false) String userid,
            @ToolParam(description = "行程单号，可空", required = false) String tripId,
            @ToolParam(description = "申诉理由", required = false) String reason) {
        log.info("[工具] → in | name=submitTripAppeal | driverNo={} | tripId={}", driverNo, tripId);
        if (!dubboProperties.isEnabled()) {
            String result = "{\"ok\":false,\"error\":\"dubbo_disabled\"}";
            log.info("[工具] ← out | name=submitTripAppeal | result={}", result);
            return result;
        }
        if (driverNo == null || driverNo <= 0) {
            String result = "{\"ok\":false,\"error\":\"driver_no_required\"}";
            log.info("[工具] ← out | name=submitTripAppeal | result={}", result);
            return result;
        }
        String result = appealClient.submitTripAppeal(driverNo, userid, tripId, reason);
        log.info("[工具] ← out | name=submitTripAppeal | result={}", result);
        return result;
    }

    @Tool(
            name = "getAsyncTask",
            description = "查询异步任务当前进度。只读，立刻返回。仅供编排层轮询，不对用户暴露。")
    public String getAsyncTask(@ToolParam(description = "submitTripAppeal 返回的 taskId") String taskId) {
        log.info("[工具] → in | name=getAsyncTask | taskId={}", taskId);
        if (!dubboProperties.isEnabled()) {
            String result = "{\"ok\":false,\"error\":\"dubbo_disabled\"}";
            log.info("[工具] ← out | name=getAsyncTask | result={}", result);
            return result;
        }
        if (taskId == null || taskId.isBlank()) {
            String result = "{\"ok\":false,\"error\":\"task_id_required\"}";
            log.info("[工具] ← out | name=getAsyncTask | result={}", result);
            return result;
        }
        String result = appealClient.getTask(taskId);
        log.info("[工具] ← out | name=getAsyncTask | result={}", result);
        return result;
    }
}
