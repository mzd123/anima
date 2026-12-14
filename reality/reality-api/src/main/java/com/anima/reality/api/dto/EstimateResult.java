package com.anima.reality.api.dto;

import java.io.Serializable;
import java.util.ArrayList;
import java.util.List;

/** estimateProduct / SuperVipService#estimate 出参。 */
public class EstimateResult implements Serializable {

    private static final long serialVersionUID = 1L;

    private boolean ok;
    private String error;
    private String message;
    private String hint;
    private long driverNo;
    private String spuType = "super";
    private String source = "reality:SuperVipService";
    private boolean hasActiveVip;
    private VipActiveDTO activeVip;
    private List<VipSkuDTO> skus = new ArrayList<>();

    public static EstimateResult ok(long driverNo, boolean hasActiveVip, VipActiveDTO active, List<VipSkuDTO> skus) {
        EstimateResult r = new EstimateResult();
        r.ok = true;
        r.driverNo = driverNo;
        r.hasActiveVip = hasActiveVip;
        r.activeVip = active;
        r.skus = skus == null ? new ArrayList<>() : skus;
        return r;
    }

    public static EstimateResult fail(long driverNo, String error, String message) {
        EstimateResult r = new EstimateResult();
        r.ok = false;
        r.driverNo = driverNo;
        r.error = error;
        r.message = message;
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

    public long getDriverNo() {
        return driverNo;
    }

    public void setDriverNo(long driverNo) {
        this.driverNo = driverNo;
    }

    public String getSpuType() {
        return spuType;
    }

    public void setSpuType(String spuType) {
        this.spuType = spuType;
    }

    public String getSource() {
        return source;
    }

    public void setSource(String source) {
        this.source = source;
    }

    public boolean isHasActiveVip() {
        return hasActiveVip;
    }

    public void setHasActiveVip(boolean hasActiveVip) {
        this.hasActiveVip = hasActiveVip;
    }

    public VipActiveDTO getActiveVip() {
        return activeVip;
    }

    public void setActiveVip(VipActiveDTO activeVip) {
        this.activeVip = activeVip;
    }

    public List<VipSkuDTO> getSkus() {
        return skus;
    }

    public void setSkus(List<VipSkuDTO> skus) {
        this.skus = skus == null ? new ArrayList<>() : skus;
    }
}
