package com.anima.reality.repo.model;

import java.math.BigDecimal;
import java.time.LocalDateTime;

public class RideOrderRow {
    private String orderId;
    private Long passengerNo;
    private String estimateToken;
    private String originName;
    private String destName;
    private String vehicleType;
    private String vehicleName;
    private BigDecimal price;
    private String status;
    private String driverName;
    private String driverPhone;
    private String carPlate;
    private BigDecimal cancelFee;
    private LocalDateTime createdAt;

    public String getOrderId() { return orderId; }
    public void setOrderId(String orderId) { this.orderId = orderId; }
    public Long getPassengerNo() { return passengerNo; }
    public void setPassengerNo(Long passengerNo) { this.passengerNo = passengerNo; }
    public String getEstimateToken() { return estimateToken; }
    public void setEstimateToken(String estimateToken) { this.estimateToken = estimateToken; }
    public String getOriginName() { return originName; }
    public void setOriginName(String originName) { this.originName = originName; }
    public String getDestName() { return destName; }
    public void setDestName(String destName) { this.destName = destName; }
    public String getVehicleType() { return vehicleType; }
    public void setVehicleType(String vehicleType) { this.vehicleType = vehicleType; }
    public String getVehicleName() { return vehicleName; }
    public void setVehicleName(String vehicleName) { this.vehicleName = vehicleName; }
    public BigDecimal getPrice() { return price; }
    public void setPrice(BigDecimal price) { this.price = price; }
    public String getStatus() { return status; }
    public void setStatus(String status) { this.status = status; }
    public String getDriverName() { return driverName; }
    public void setDriverName(String driverName) { this.driverName = driverName; }
    public String getDriverPhone() { return driverPhone; }
    public void setDriverPhone(String driverPhone) { this.driverPhone = driverPhone; }
    public String getCarPlate() { return carPlate; }
    public void setCarPlate(String carPlate) { this.carPlate = carPlate; }
    public BigDecimal getCancelFee() { return cancelFee; }
    public void setCancelFee(BigDecimal cancelFee) { this.cancelFee = cancelFee; }
    public LocalDateTime getCreatedAt() { return createdAt; }
    public void setCreatedAt(LocalDateTime createdAt) { this.createdAt = createdAt; }
}
