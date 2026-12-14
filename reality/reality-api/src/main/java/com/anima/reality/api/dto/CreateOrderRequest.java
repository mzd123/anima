package com.anima.reality.api.dto;

import java.io.Serializable;

/** createProductOrder 入参（由预估 SKU 字段构成）。 */
public class CreateOrderRequest implements Serializable {

    private static final long serialVersionUID = 1L;

    private String skuId;
    private String spuNo;
    private String applyOrderToken;
    private String name;
    private String sellingPrice;
    private String price;
    private Integer cardType;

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

    public String getApplyOrderToken() {
        return applyOrderToken;
    }

    public void setApplyOrderToken(String applyOrderToken) {
        this.applyOrderToken = applyOrderToken;
    }

    public String getName() {
        return name;
    }

    public void setName(String name) {
        this.name = name;
    }

    public String getSellingPrice() {
        return sellingPrice;
    }

    public void setSellingPrice(String sellingPrice) {
        this.sellingPrice = sellingPrice;
    }

    public String getPrice() {
        return price;
    }

    public void setPrice(String price) {
        this.price = price;
    }

    public Integer getCardType() {
        return cardType;
    }

    public void setCardType(Integer cardType) {
        this.cardType = cardType;
    }
}
