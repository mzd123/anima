package com.anima.reality.mapper;

import com.anima.reality.repo.model.TripAppealRow;
import org.apache.ibatis.annotations.Mapper;
import org.apache.ibatis.annotations.Param;

import java.math.BigDecimal;

@Mapper
public interface TripAppealMapper {

    int insertSubmitted(@Param("applyId") String applyId,
                        @Param("tripId") String tripId,
                        @Param("driverNo") long driverNo,
                        @Param("userid") String userid,
                        @Param("reason") String reason,
                        @Param("taskId") String taskId);

    TripAppealRow findById(@Param("applyId") String applyId);

    TripAppealRow findByTripId(@Param("tripId") String tripId);

    TripAppealRow findOpenByDriver(@Param("driverNo") long driverNo);

    int markReviewing(@Param("applyId") String applyId);

    int markApproved(@Param("applyId") String applyId,
                     @Param("resultAmount") BigDecimal resultAmount,
                     @Param("resultMessage") String resultMessage);

    int markRejected(@Param("applyId") String applyId,
                     @Param("resultMessage") String resultMessage);

    int markFailed(@Param("applyId") String applyId, @Param("failReason") String failReason);
}
