package com.anima.reality.mapper;

import com.anima.reality.repo.model.VipOrderRow;
import org.apache.ibatis.annotations.Mapper;
import org.apache.ibatis.annotations.Param;

import java.math.BigDecimal;

@Mapper
public interface VipOrderMapper {

    int insertCreated(@Param("orderId") String orderId,
                      @Param("driverNo") long driverNo,
                      @Param("skuId") String skuId,
                      @Param("spuNo") String spuNo,
                      @Param("applyOrderToken") String applyOrderToken,
                      @Param("name") String name,
                      @Param("cardType") Integer cardType,
                      @Param("price") BigDecimal price);

    VipOrderRow findById(@Param("orderId") String orderId);

    int markPaid(@Param("orderId") String orderId, @Param("cardNo") String cardNo);
}
