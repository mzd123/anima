package com.anima.reality.api.dto;

import java.io.Serializable;

/** 司机当前生效中的超级版卡。 */
public class VipActiveDTO implements Serializable {

    private static final long serialVersionUID = 1L;

    private Integer cardType;
    private String cardTypeLabel;
    private String cardNo;
    private Long expireTime;
    private String minAddIncome;
    private String maxAddIncome;
    private String totalIncome;

    public Integer getCardType() {
        return cardType;
    }

    public void setCardType(Integer cardType) {
        this.cardType = cardType;
    }

    public String getCardTypeLabel() {
        return cardTypeLabel;
    }

    public void setCardTypeLabel(String cardTypeLabel) {
        this.cardTypeLabel = cardTypeLabel;
    }

    public String getCardNo() {
        return cardNo;
    }

    public void setCardNo(String cardNo) {
        this.cardNo = cardNo;
    }

    public Long getExpireTime() {
        return expireTime;
    }

    public void setExpireTime(Long expireTime) {
        this.expireTime = expireTime;
    }

    public String getMinAddIncome() {
        return minAddIncome;
    }

    public void setMinAddIncome(String minAddIncome) {
        this.minAddIncome = minAddIncome;
    }

    public String getMaxAddIncome() {
        return maxAddIncome;
    }

    public void setMaxAddIncome(String maxAddIncome) {
        this.maxAddIncome = maxAddIncome;
    }

    public String getTotalIncome() {
        return totalIncome;
    }

    public void setTotalIncome(String totalIncome) {
        this.totalIncome = totalIncome;
    }
}
