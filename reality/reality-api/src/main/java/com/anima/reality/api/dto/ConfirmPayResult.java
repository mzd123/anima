package com.anima.reality.api.dto;

import java.io.Serializable;

public class ConfirmPayResult implements Serializable {

    private static final long serialVersionUID = 1L;

    private boolean ok;
    private String error;
    private String message;
    private String hint;
    private String orderId;
    private String skuId;
    private String name;
    private String price;
    private String cardNo;
    private String status;
    private long driverNo;
    private String source = "reality:SuperVipService";

    public static ConfirmPayResult ok(String orderId, long driverNo, String skuId, String name,
                                      String price, String cardNo) {
        ConfirmPayResult r = new ConfirmPayResult();
        r.ok = true;
        r.orderId = orderId;
        r.driverNo = driverNo;
        r.skuId = skuId;
        r.name = name;
        r.price = price;
        r.cardNo = cardNo;
        r.status = "paid";
        return r;
    }

    public static ConfirmPayResult fail(String orderId, String error, String message, String hint) {
        ConfirmPayResult r = new ConfirmPayResult();
        r.ok = false;
        r.orderId = orderId;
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

    public String getCardNo() {
        return cardNo;
    }

    public void setCardNo(String cardNo) {
        this.cardNo = cardNo;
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
