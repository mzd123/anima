package com.anima.reality.mapper;

import com.anima.reality.repo.model.VipActiveRow;
import org.apache.ibatis.annotations.Mapper;
import org.apache.ibatis.annotations.Param;

import java.math.BigDecimal;
import java.time.LocalDateTime;

@Mapper
public interface VipDriverActiveMapper {

    VipActiveRow findActive(@Param("driverNo") long driverNo);

    int upsert(@Param("driverNo") long driverNo,
               @Param("cardType") int cardType,
               @Param("cardNo") String cardNo,
               @Param("orderId") String orderId,
               @Param("expireTime") LocalDateTime expireTime,
               @Param("minAddIncome") BigDecimal minAddIncome);
}
