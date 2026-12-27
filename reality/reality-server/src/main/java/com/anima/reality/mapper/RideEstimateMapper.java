package com.anima.reality.mapper;

import com.anima.reality.repo.model.RideEstimateRow;
import org.apache.ibatis.annotations.Mapper;
import org.apache.ibatis.annotations.Param;

@Mapper
public interface RideEstimateMapper {
    int insert(RideEstimateRow row);

    RideEstimateRow findByToken(@Param("estimateToken") String estimateToken);
}
