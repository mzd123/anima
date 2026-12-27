package com.anima.reality.api.dto;

import java.io.Serializable;

public class RideQueryResult implements Serializable {
    private static final long serialVersionUID = 1L;
    private boolean ok;
    private String error;
    private String message;
    private String hint;
    private long passengerNo;
    private String orderId;
    private String status;
    private String statusText;
    private String originName;
    private String destName;
    private String vehicleName;
    private String price;
    private String driverName;
    private String driverPhone;
    private String carPlate;
    private Integer etaMinutes;

    public static RideQueryResult fail(long passengerNo, String error, String message) {
        RideQueryResult r = new RideQueryResult();
        r.ok = false;
        r.passengerNo = passengerNo;
        r.error = error;
        r.message = message;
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
    public String getOrderId() { return orderId; }
    public void setOrderId(String orderId) { this.orderId = orderId; }
    public String getStatus() { return status; }
    public void setStatus(String status) { this.status = status; }
    public String getStatusText() { return statusText; }
    public void setStatusText(String statusText) { this.statusText = statusText; }
    public String getOriginName() { return originName; }
    public void setOriginName(String originName) { this.originName = originName; }
    public String getDestName() { return destName; }
    public void setDestName(String destName) { this.destName = destName; }
    public String getVehicleName() { return vehicleName; }
    public void setVehicleName(String vehicleName) { this.vehicleName = vehicleName; }
    public String getPrice() { return price; }
    public void setPrice(String price) { this.price = price; }
    public String getDriverName() { return driverName; }
    public void setDriverName(String driverName) { this.driverName = driverName; }
    public String getDriverPhone() { return driverPhone; }
    public void setDriverPhone(String driverPhone) { this.driverPhone = driverPhone; }
    public String getCarPlate() { return carPlate; }
    public void setCarPlate(String carPlate) { this.carPlate = carPlate; }
    public Integer getEtaMinutes() { return etaMinutes; }
    public void setEtaMinutes(Integer etaMinutes) { this.etaMinutes = etaMinutes; }
}
