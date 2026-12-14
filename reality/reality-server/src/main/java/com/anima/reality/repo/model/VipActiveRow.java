package com.anima.reality.repo.model;

import java.math.BigDecimal;
import java.time.LocalDateTime;

/** vip_driver_active 行。 */
public class VipActiveRow {

    private Integer cardType;
    private String cardNo;
    private LocalDateTime expireTime;
    private BigDecimal minAddIncome;
    private BigDecimal maxAddIncome;
    private BigDecimal totalIncome;

    public Integer getCardType() {
        return cardType;
    }

    public void setCardType(Integer cardType) {
        this.cardType = cardType;
    }

    public String getCardNo() {
        return cardNo;
    }

    public void setCardNo(String cardNo) {
        this.cardNo = cardNo;
    }

    public LocalDateTime getExpireTime() {
        return expireTime;
    }

    public void setExpireTime(LocalDateTime expireTime) {
        this.expireTime = expireTime;
    }

    public BigDecimal getMinAddIncome() {
        return minAddIncome;
    }

    public void setMinAddIncome(BigDecimal minAddIncome) {
        this.minAddIncome = minAddIncome;
    }

    public BigDecimal getMaxAddIncome() {
        return maxAddIncome;
    }

    public void setMaxAddIncome(BigDecimal maxAddIncome) {
        this.maxAddIncome = maxAddIncome;
    }

    public BigDecimal getTotalIncome() {
        return totalIncome;
    }

    public void setTotalIncome(BigDecimal totalIncome) {
        this.totalIncome = totalIncome;
    }
}
