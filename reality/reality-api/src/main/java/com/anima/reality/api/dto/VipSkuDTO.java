package com.anima.reality.api.dto;

import java.io.Serializable;
import java.math.BigDecimal;
import java.util.ArrayList;
import java.util.List;

/** 超级版可售 SKU（与 MCP estimateProduct.skus[] 字段对齐）。 */
public class VipSkuDTO implements Serializable {

    private static final long serialVersionUID = 1L;

    private String skuId;
    private String spuNo;
    private String spuType = "super";
    private String name;
    /** 展示用价格字符串，如 9.90 */
    private String price;
    private String sellingPrice;
    private String crossedPrice;
    private String applyOrderToken;
    private String minAddIncome;
    private Integer cardType;
    private Integer firstBuyFlag;
    private Integer stockQuantity;
    private String cornerMark;
    private List<VipEquityDTO> equities = new ArrayList<>();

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

    public String getPrice() {
        return price;
    }

    public void setPrice(String price) {
        this.price = price;
    }

    public String getSellingPrice() {
        return sellingPrice;
    }

    public void setSellingPrice(String sellingPrice) {
        this.sellingPrice = sellingPrice;
    }

    public String getCrossedPrice() {
        return crossedPrice;
    }

    public void setCrossedPrice(String crossedPrice) {
        this.crossedPrice = crossedPrice;
    }

    public String getApplyOrderToken() {
        return applyOrderToken;
    }

    public void setApplyOrderToken(String applyOrderToken) {
        this.applyOrderToken = applyOrderToken;
    }

    public String getMinAddIncome() {
        return minAddIncome;
    }

    public void setMinAddIncome(String minAddIncome) {
        this.minAddIncome = minAddIncome;
    }

    public Integer getCardType() {
        return cardType;
    }

    public void setCardType(Integer cardType) {
        this.cardType = cardType;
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

    public List<VipEquityDTO> getEquities() {
        return equities;
    }

    public void setEquities(List<VipEquityDTO> equities) {
        this.equities = equities == null ? new ArrayList<>() : equities;
    }

    public static String money(BigDecimal v) {
        if (v == null) {
            return "";
        }
        return v.stripTrailingZeros().toPlainString();
    }
}
