package com.anima.reality.repo.model;

import java.time.LocalDateTime;

public class RideEstimateRow {
    private String estimateToken;
    private Long passengerNo;
    private String originPoiId;
    private String destPoiId;
    private String originName;
    private String destName;
    private String vehiclesJson;
    private LocalDateTime expireAt;

    public String getEstimateToken() { return estimateToken; }
    public void setEstimateToken(String estimateToken) { this.estimateToken = estimateToken; }
    public Long getPassengerNo() { return passengerNo; }
    public void setPassengerNo(Long passengerNo) { this.passengerNo = passengerNo; }
    public String getOriginPoiId() { return originPoiId; }
    public void setOriginPoiId(String originPoiId) { this.originPoiId = originPoiId; }
    public String getDestPoiId() { return destPoiId; }
    public void setDestPoiId(String destPoiId) { this.destPoiId = destPoiId; }
    public String getOriginName() { return originName; }
    public void setOriginName(String originName) { this.originName = originName; }
    public String getDestName() { return destName; }
    public void setDestName(String destName) { this.destName = destName; }
    public String getVehiclesJson() { return vehiclesJson; }
    public void setVehiclesJson(String vehiclesJson) { this.vehiclesJson = vehiclesJson; }
    public LocalDateTime getExpireAt() { return expireAt; }
    public void setExpireAt(LocalDateTime expireAt) { this.expireAt = expireAt; }
}
