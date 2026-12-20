package com.anima.mcp.dubbo;

/**
 * 行程申诉：发起 / 查任务。默认经 Dubbo 调 reality。
 */
public interface AppealClient {

    String submitTripAppeal(long driverNo, String userid, String tripId, String reason);

    String getTask(String taskId);
}
