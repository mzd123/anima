package com.anima.reality.api.dto;

import java.io.Serializable;

public class RideVehicleDTO implements Serializable {
    private static final long serialVersionUID = 1L;
    private String vehicleType;
    private String name;
    private String price;
    private Integer etaMinutes;

    public String getVehicleType() { return vehicleType; }
    public void setVehicleType(String vehicleType) { this.vehicleType = vehicleType; }
    public String getName() { return name; }
    public void setName(String name) { this.name = name; }
    public String getPrice() { return price; }
    public void setPrice(String price) { this.price = price; }
    public Integer getEtaMinutes() { return etaMinutes; }
    public void setEtaMinutes(Integer etaMinutes) { this.etaMinutes = etaMinutes; }
}
