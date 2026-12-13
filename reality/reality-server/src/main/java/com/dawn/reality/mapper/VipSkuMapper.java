package com.dawn.reality.mapper;

import com.dawn.reality.repo.model.VipSkuRow;
import org.apache.ibatis.annotations.Mapper;
import org.apache.ibatis.annotations.Param;

import java.util.List;

@Mapper
public interface VipSkuMapper {

    List<VipSkuRow> listOnSale();

    VipSkuRow findOnSaleById(@Param("skuId") String skuId);
}
