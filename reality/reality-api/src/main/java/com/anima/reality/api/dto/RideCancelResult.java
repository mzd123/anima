package com.anima.reality.api.dto;

import java.io.Serializable;

public class RideCancelResult implements Serializable {
    private static final long serialVersionUID = 1L;
    private boolean ok;
    private String error;
    private String message;
    private String hint;
    private long passengerNo;
    private String orderId;
    private String status;
    private boolean requiresConfirmation;
    private String cancelFee;

    public static RideCancelResult fail(long passengerNo, String orderId, String error, String message, String hint) {
        RideCancelResult r = new RideCancelResult();
        r.ok = false;
        r.passengerNo = passengerNo;
        r.orderId = orderId;
        r.error = error;
        r.message = message;
        r.hint = hint;
        return r;
    }

    public boolean isOk() { return ok; }
    public void setOk(boolean ok) { this.ok = ok; }
    public String getError() { return error; }
    public void setError(String error) { this.error = error; }
    public String getMessage() { return message; }
    public void setMessage(String message) { this.message = message; }
    public String getHint() { return hint; }
    public void setHint(String hint) { this.hint = hint; }
    public long getPassengerNo() { return passengerNo; }
    public void setPassengerNo(long passengerNo) { this.passengerNo = passengerNo; }
    public String getOrderId() { return orderId; }
    public void setOrderId(String orderId) { this.orderId = orderId; }
    public String getStatus() { return status; }
    public void setStatus(String status) { this.status = status; }
    public boolean isRequiresConfirmation() { return requiresConfirmation; }
    public void setRequiresConfirmation(boolean requiresConfirmation) { this.requiresConfirmation = requiresConfirmation; }
    public String getCancelFee() { return cancelFee; }
    public void setCancelFee(String cancelFee) { this.cancelFee = cancelFee; }
}
