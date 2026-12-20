package com.anima.reality.mapper;

import com.anima.reality.repo.model.AsyncTaskRow;
import org.apache.ibatis.annotations.Mapper;
import org.apache.ibatis.annotations.Param;

import java.util.List;

@Mapper
public interface AsyncTaskMapper {

    int insertAccepted(@Param("taskId") String taskId,
                       @Param("taskType") String taskType,
                       @Param("bizId") String bizId,
                       @Param("driverNo") long driverNo,
                       @Param("userid") String userid,
                       @Param("idempotencyKey") String idempotencyKey);

    AsyncTaskRow findById(@Param("taskId") String taskId);

    AsyncTaskRow findByIdempotency(@Param("idempotencyKey") String idempotencyKey);

    List<AsyncTaskRow> listOpen();

    int markWorking(@Param("taskId") String taskId);

    int markCompleted(@Param("taskId") String taskId,
                      @Param("progress") String progress,
                      @Param("resultJson") String resultJson);

    int markFailed(@Param("taskId") String taskId, @Param("error") String error);

    int insertEvent(@Param("taskId") String taskId,
                    @Param("applyId") String applyId,
                    @Param("fromStatus") String fromStatus,
                    @Param("toStatus") String toStatus,
                    @Param("message") String message);
}
