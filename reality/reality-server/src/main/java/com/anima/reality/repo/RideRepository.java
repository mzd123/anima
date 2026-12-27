package com.anima.reality.repo;

import com.anima.reality.api.dto.RidePoiDTO;
import com.anima.reality.api.dto.RideVehicleDTO;
import com.anima.reality.mapper.RideEstimateMapper;
import com.anima.reality.mapper.RideOrderMapper;
import com.anima.reality.mapper.RidePoiMapper;
import com.anima.reality.repo.model.RideEstimateRow;
import com.anima.reality.repo.model.RideOrderRow;
import com.anima.reality.repo.model.RidePoiRow;
import com.fasterxml.jackson.core.type.TypeReference;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.springframework.stereotype.Repository;

import java.math.BigDecimal;
import java.util.Collections;
import java.util.List;
import java.util.Optional;

@Repository
public class RideRepository {

    private final RidePoiMapper ridePoiMapper;
    private final RideEstimateMapper rideEstimateMapper;
    private final RideOrderMapper rideOrderMapper;
    private final ObjectMapper objectMapper;

    public RideRepository(RidePoiMapper ridePoiMapper,
                          RideEstimateMapper rideEstimateMapper,
                          RideOrderMapper rideOrderMapper,
                          ObjectMapper objectMapper) {
        this.ridePoiMapper = ridePoiMapper;
        this.rideEstimateMapper = rideEstimateMapper;
        this.rideOrderMapper = rideOrderMapper;
        this.objectMapper = objectMapper;
    }

    public List<RidePoiDTO> searchPoi(String keyword) {
        return ridePoiMapper.search(keyword).stream().map(this::toPoi).toList();
    }

    public Optional<RidePoiRow> findPoi(String poiId) {
        return Optional.ofNullable(ridePoiMapper.findById(poiId));
    }

    public void insertEstimate(RideEstimateRow row) {
        rideEstimateMapper.insert(row);
    }

    public Optional<RideEstimateRow> findEstimate(String token) {
        return Optional.ofNullable(rideEstimateMapper.findByToken(token));
    }

    public List<RideVehicleDTO> parseVehicles(String json) {
        if (json == null || json.isBlank()) {
            return Collections.emptyList();
        }
        try {
            return objectMapper.readValue(json, new TypeReference<List<RideVehicleDTO>>() {});
        } catch (Exception e) {
            return Collections.emptyList();
        }
    }

    public String toJson(Object value) {
        try {
            return objectMapper.writeValueAsString(value);
        } catch (Exception e) {
            return "[]";
        }
    }

    public void insertOrder(RideOrderRow row) {
        rideOrderMapper.insert(row);
    }

    public Optional<RideOrderRow> findOrder(String orderId) {
        return Optional.ofNullable(rideOrderMapper.findById(orderId));
    }

    public Optional<RideOrderRow> findActive(long passengerNo) {
        return Optional.ofNullable(rideOrderMapper.findActive(passengerNo));
    }

    public void updateProgress(String orderId, String status, String driverName, String phone, String plate) {
        rideOrderMapper.updateProgress(orderId, status, driverName, phone, plate);
    }

    public int markCancelled(String orderId, BigDecimal fee) {
        return rideOrderMapper.markCancelled(orderId, fee);
    }

    private RidePoiDTO toPoi(RidePoiRow row) {
        RidePoiDTO dto = new RidePoiDTO();
        dto.setPoiId(row.getPoiId());
        dto.setName(row.getName());
        dto.setCity(row.getCity());
        dto.setDistrict(row.getDistrict());
        dto.setLng(row.getLng() == null ? "" : row.getLng().toPlainString());
        dto.setLat(row.getLat() == null ? "" : row.getLat().toPlainString());
        return dto;
    }
}
