package com.anima.reality.api.dto;

import java.io.Serializable;

public class CreateOrderResult implements Serializable {

    private static final long serialVersionUID = 1L;

    private boolean ok;
    private String error;
    private String message;
    private String hint;
    private String orderId;
    private String skuId;
    private String spuNo;
    private String name;
    private String price;
    private String payPrice;
    private String status;
    private long driverNo;
    private String source = "reality:SuperVipService";

    public static CreateOrderResult ok(String orderId, long driverNo, String skuId, String spuNo,
                                       String name, String price) {
        CreateOrderResult r = new CreateOrderResult();
        r.ok = true;
        r.orderId = orderId;
        r.driverNo = driverNo;
        r.skuId = skuId;
        r.spuNo = spuNo;
        r.name = name;
        r.price = price;
        r.payPrice = price;
        r.status = "created";
        return r;
    }

    public static CreateOrderResult fail(long driverNo, String error, String message, String hint) {
        CreateOrderResult r = new CreateOrderResult();
        r.ok = false;
        r.driverNo = driverNo;
        r.error = error;
        r.message = message;
        r.hint = hint;
        return r;
    }

    public boolean isOk() {
        return ok;
    }

    public void setOk(boolean ok) {
        this.ok = ok;
    }

    public String getError() {
        return error;
    }

    public void setError(String error) {
        this.error = error;
    }

    public String getMessage() {
        return message;
    }

    public void setMessage(String message) {
        this.message = message;
    }

    public String getHint() {
        return hint;
    }

    public void setHint(String hint) {
        this.hint = hint;
    }

    public String getOrderId() {
        return orderId;
    }

    public void setOrderId(String orderId) {
        this.orderId = orderId;
    }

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

    public String getPayPrice() {
        return payPrice;
    }

    public void setPayPrice(String payPrice) {
        this.payPrice = payPrice;
    }

    public String getStatus() {
        return status;
    }

    public void setStatus(String status) {
        this.status = status;
    }

    public long getDriverNo() {
        return driverNo;
    }

    public void setDriverNo(long driverNo) {
        this.driverNo = driverNo;
    }

    public String getSource() {
        return source;
    }

    public void setSource(String source) {
        this.source = source;
    }
}
