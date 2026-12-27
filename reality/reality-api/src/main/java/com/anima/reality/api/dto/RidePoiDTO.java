package com.anima.reality.api.dto;

import java.io.Serializable;

public class RidePoiDTO implements Serializable {
    private static final long serialVersionUID = 1L;
    private String poiId;
    private String name;
    private String city;
    private String district;
    private String lng;
    private String lat;

    public String getPoiId() { return poiId; }
    public void setPoiId(String poiId) { this.poiId = poiId; }
    public String getName() { return name; }
    public void setName(String name) { this.name = name; }
    public String getCity() { return city; }
    public void setCity(String city) { this.city = city; }
    public String getDistrict() { return district; }
    public void setDistrict(String district) { this.district = district; }
    public String getLng() { return lng; }
    public void setLng(String lng) { this.lng = lng; }
    public String getLat() { return lat; }
    public void setLat(String lat) { this.lat = lat; }
}
