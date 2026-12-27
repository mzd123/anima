package com.anima.reality.mapper;

import com.anima.reality.repo.model.RideOrderRow;
import org.apache.ibatis.annotations.Mapper;
import org.apache.ibatis.annotations.Param;

import java.math.BigDecimal;

@Mapper
public interface RideOrderMapper {
    int insert(RideOrderRow row);

    RideOrderRow findById(@Param("orderId") String orderId);

    RideOrderRow findActive(@Param("passengerNo") long passengerNo);

    int updateProgress(@Param("orderId") String orderId,
                       @Param("status") String status,
                       @Param("driverName") String driverName,
                       @Param("driverPhone") String driverPhone,
                       @Param("carPlate") String carPlate);

    int markCancelled(@Param("orderId") String orderId, @Param("cancelFee") BigDecimal cancelFee);
}
