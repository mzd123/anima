package com.anima.reality.repo.model;

import java.math.BigDecimal;

/** vip_sku 行。 */
public class VipSkuRow {

    private String skuId;
    private String spuNo;
    private String spuType;
    private String name;
    private Integer cardType;
    private BigDecimal sellingPrice;
    private BigDecimal crossedPrice;
    private BigDecimal minAddIncome;
    private String applyOrderToken;
    private Integer firstBuyFlag;
    private Integer stockQuantity;
    private String cornerMark;
    private String equitiesJson;

    public String getSkuId() {
        return skuId;
    }

    public void setSkuId(String skuId) {
        this.skuId = skuId;
    }

    public String getSpuNo() {
        return spuNo;
    }

    public void setSpuNo(String spuNo) {
        this.spuNo = spuNo;
    }

    public String getSpuType() {
        return spuType;
    }

    public void setSpuType(String spuType) {
        this.spuType = spuType;
    }

    public String getName() {
        return name;
    }

    public void setName(String name) {
        this.name = name;
    }

    public Integer getCardType() {
        return cardType;
    }

    public void setCardType(Integer cardType) {
        this.cardType = cardType;
    }

    public BigDecimal getSellingPrice() {
        return sellingPrice;
    }

    public void setSellingPrice(BigDecimal sellingPrice) {
        this.sellingPrice = sellingPrice;
    }

    public BigDecimal getCrossedPrice() {
        return crossedPrice;
    }

    public void setCrossedPrice(BigDecimal crossedPrice) {
        this.crossedPrice = crossedPrice;
    }

    public BigDecimal getMinAddIncome() {
        return minAddIncome;
    }

    public void setMinAddIncome(BigDecimal minAddIncome) {
        this.minAddIncome = minAddIncome;
    }

    public String getApplyOrderToken() {
        return applyOrderToken;
    }

    public void setApplyOrderToken(String applyOrderToken) {
        this.applyOrderToken = applyOrderToken;
    }

    public Integer getFirstBuyFlag() {
        return firstBuyFlag;
    }

    public void setFirstBuyFlag(Integer firstBuyFlag) {
        this.firstBuyFlag = firstBuyFlag;
    }

    public Integer getStockQuantity() {
        return stockQuantity;
    }

    public void setStockQuantity(Integer stockQuantity) {
        this.stockQuantity = stockQuantity;
    }

    public String getCornerMark() {
        return cornerMark;
    }

    public void setCornerMark(String cornerMark) {
        this.cornerMark = cornerMark;
    }

    public String getEquitiesJson() {
        return equitiesJson;
    }

    public void setEquitiesJson(String equitiesJson) {
        this.equitiesJson = equitiesJson;
    }
}
