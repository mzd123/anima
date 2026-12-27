package com.anima.reality.api.dto;

import java.io.Serializable;

public class RideOrderResult implements Serializable {
    private static final long serialVersionUID = 1L;
    private boolean ok;
    private String error;
    private String message;
    private String hint;
    private long passengerNo;
    private String orderId;
    private String status;
    private String originName;
    private String destName;
    private String vehicleType;
    private String vehicleName;
    private String price;

    public static RideOrderResult fail(long passengerNo, String error, String message, String hint) {
        RideOrderResult r = new RideOrderResult();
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
    public String getOrderId() { return orderId; }
    public void setOrderId(String orderId) { this.orderId = orderId; }
    public String getStatus() { return status; }
    public void setStatus(String status) { this.status = status; }
    public String getOriginName() { return originName; }
    public void setOriginName(String originName) { this.originName = originName; }
    public String getDestName() { return destName; }
    public void setDestName(String destName) { this.destName = destName; }
    public String getVehicleType() { return vehicleType; }
    public void setVehicleType(String vehicleType) { this.vehicleType = vehicleType; }
    public String getVehicleName() { return vehicleName; }
    public void setVehicleName(String vehicleName) { this.vehicleName = vehicleName; }
    public String getPrice() { return price; }
    public void setPrice(String price) { this.price = price; }
}
