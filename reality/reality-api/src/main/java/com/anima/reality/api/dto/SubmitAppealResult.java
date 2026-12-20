package com.anima.reality.api.dto;

import java.io.Serializable;

public class SubmitAppealResult implements Serializable {

    private static final long serialVersionUID = 1L;

    private boolean ok;
    private String error;
    private String message;
    private String hint;
    private String taskId;
    private String applyId;
    private String tripId;
    private String status;
    private String progress;
    private boolean reused;
    private long driverNo;
    private String source = "reality:AppealService";

    public static SubmitAppealResult accepted(String taskId, String applyId, String tripId,
                                              long driverNo, boolean reused) {
        SubmitAppealResult r = new SubmitAppealResult();
        r.ok = true;
        r.taskId = taskId;
        r.applyId = applyId;
        r.tripId = tripId;
        r.driverNo = driverNo;
        r.status = "accepted";
        r.progress = "accepted";
        r.reused = reused;
        r.message = reused ? "已有进行中的申诉，继续等待平台审核" : "申诉已受理，平台开始自动审核";
        return r;
    }

    public static SubmitAppealResult fail(long driverNo, String error, String message, String hint) {
        SubmitAppealResult r = new SubmitAppealResult();
        r.ok = false;
        r.driverNo = driverNo;
        r.error = error;
        r.message = message;
        r.hint = hint;
        r.status = "failed";
        r.progress = "failed";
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

    public String getTaskId() {
        return taskId;
    }

    public void setTaskId(String taskId) {
        this.taskId = taskId;
    }

    public String getApplyId() {
        return applyId;
    }

    public void setApplyId(String applyId) {
        this.applyId = applyId;
    }

    public String getTripId() {
        return tripId;
    }

    public void setTripId(String tripId) {
        this.tripId = tripId;
    }

    public String getStatus() {
        return status;
    }

    public void setStatus(String status) {
        this.status = status;
    }

    public String getProgress() {
        return progress;
    }

    public void setProgress(String progress) {
        this.progress = progress;
    }

    public boolean isReused() {
        return reused;
    }

    public void setReused(boolean reused) {
        this.reused = reused;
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
