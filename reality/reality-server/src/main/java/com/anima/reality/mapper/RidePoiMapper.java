package com.anima.reality.mapper;

import com.anima.reality.repo.model.RidePoiRow;
import org.apache.ibatis.annotations.Mapper;
import org.apache.ibatis.annotations.Param;

import java.util.List;

@Mapper
public interface RidePoiMapper {
    List<RidePoiRow> search(@Param("keyword") String keyword);

    RidePoiRow findById(@Param("poiId") String poiId);
}
