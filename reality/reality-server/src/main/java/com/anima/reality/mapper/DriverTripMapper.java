package com.anima.reality.mapper;

import com.anima.reality.repo.model.DriverTripRow;
import org.apache.ibatis.annotations.Mapper;
import org.apache.ibatis.annotations.Param;

@Mapper
public interface DriverTripMapper {

    DriverTripRow findById(@Param("tripId") String tripId);

    DriverTripRow findLatestAppealable(@Param("driverNo") long driverNo);

    DriverTripRow findAppealing(@Param("driverNo") long driverNo);

    int markStatus(@Param("tripId") String tripId,
                   @Param("fromStatus") String fromStatus,
                   @Param("toStatus") String toStatus);
}
