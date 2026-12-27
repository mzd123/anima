package com.anima.reality.api.dto;

import java.io.Serializable;
import java.util.ArrayList;
import java.util.List;

public class SearchPoiResult implements Serializable {
    private static final long serialVersionUID = 1L;
    private boolean ok;
    private String error;
    private String message;
    private String keyword;
    private List<RidePoiDTO> pois = new ArrayList<>();

    public static SearchPoiResult ok(String keyword, List<RidePoiDTO> pois) {
        SearchPoiResult r = new SearchPoiResult();
        r.ok = true;
        r.keyword = keyword;
        r.pois = pois == null ? new ArrayList<>() : pois;
        return r;
    }

    public static SearchPoiResult fail(String error, String message) {
        SearchPoiResult r = new SearchPoiResult();
        r.ok = false;
        r.error = error;
        r.message = message;
        return r;
    }

    public boolean isOk() { return ok; }
    public void setOk(boolean ok) { this.ok = ok; }
    public String getError() { return error; }
    public void setError(String error) { this.error = error; }
    public String getMessage() { return message; }
    public void setMessage(String message) { this.message = message; }
    public String getKeyword() { return keyword; }
    public void setKeyword(String keyword) { this.keyword = keyword; }
    public List<RidePoiDTO> getPois() { return pois; }
    public void setPois(List<RidePoiDTO> pois) { this.pois = pois == null ? new ArrayList<>() : pois; }
}
