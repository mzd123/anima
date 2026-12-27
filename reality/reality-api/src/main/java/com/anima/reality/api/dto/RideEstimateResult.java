package com.anima.reality.api.dto;

import java.io.Serializable;
import java.util.ArrayList;
import java.util.List;

public class RideEstimateResult implements Serializable {
    private static final long serialVersionUID = 1L;
    private boolean ok;
    private String error;
    private String message;
    private String hint;
    private long passengerNo;
    private String estimateToken;
    private String originPoiId;
    private String destPoiId;
    private String originName;
    private String destName;
    private String expireAt;
    private List<RideVehicleDTO> vehicles = new ArrayList<>();

    public static RideEstimateResult fail(long passengerNo, String error, String message, String hint) {
        RideEstimateResult r = new RideEstimateResult();
        r.ok = false;
        r.passengerNo = passengerNo;
        r.error = error;
        r.message = message;
        r.hint = hint;
        return r;
    }

    public boolean isOk() { return ok; }
    public void setOk(boolean ok) { this.ok = ok; }
    public String getError() { return error; }
    public void setError(String error) { this.error = error; }
    public String getMessage() { return message; }
    public void setMessage(String message) { this.message = message; }
    public String getHint() { return hint; }
    public void setHint(String hint) { this.hint = hint; }
    public long getPassengerNo() { return passengerNo; }
    public void setPassengerNo(long passengerNo) { this.passengerNo = passengerNo; }
    public String getEstimateToken() { return estimateToken; }
    public void setEstimateToken(String estimateToken) { this.estimateToken = estimateToken; }
    public String getOriginPoiId() { return originPoiId; }
    public void setOriginPoiId(String originPoiId) { this.originPoiId = originPoiId; }
    public String getDestPoiId() { return destPoiId; }
    public void setDestPoiId(String destPoiId) { this.destPoiId = destPoiId; }
    public String getOriginName() { return originName; }
    public void setOriginName(String originName) { this.originName = originName; }
    public String getDestName() { return destName; }
    public void setDestName(String destName) { this.destName = destName; }
    public String getExpireAt() { return expireAt; }
    public void setExpireAt(String expireAt) { this.expireAt = expireAt; }
    public List<RideVehicleDTO> getVehicles() { return vehicles; }
    public void setVehicles(List<RideVehicleDTO> vehicles) {
        this.vehicles = vehicles == null ? new ArrayList<>() : vehicles;
    }
}
