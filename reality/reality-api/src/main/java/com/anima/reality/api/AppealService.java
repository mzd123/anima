package com.anima.reality.api;

import com.anima.reality.api.dto.AsyncTaskResult;
import com.anima.reality.api.dto.SubmitAppealResult;

/**
 * 行程判责申诉 Dubbo 契约（reality-server 提供，limbs MCP 消费）。
 * <p>
 * 对应 MCP：submitTripAppeal / getAsyncTask。
 * submit 立刻返回句柄；审核在 reality 后台执行。getTask 只读当前进度。
 */
public interface AppealService {

    SubmitAppealResult submitTripAppeal(long driverNo, String userid, String tripId, String reason);

    AsyncTaskResult getTask(String taskId);
}
