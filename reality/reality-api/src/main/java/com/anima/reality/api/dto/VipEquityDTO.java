package com.anima.reality.api.dto;

import java.io.Serializable;

public class VipEquityDTO implements Serializable {

    private static final long serialVersionUID = 1L;

    private Integer equityType;
    private Integer maxTimes;

    public Integer getEquityType() {
        return equityType;
    }

    public void setEquityType(Integer equityType) {
        this.equityType = equityType;
    }

    public Integer getMaxTimes() {
        return maxTimes;
    }

    public void setMaxTimes(Integer maxTimes) {
        this.maxTimes = maxTimes;
    }
}
