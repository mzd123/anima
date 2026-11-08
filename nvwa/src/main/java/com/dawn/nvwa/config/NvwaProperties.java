package com.dawn.nvwa.config;

import org.springframework.boot.context.properties.ConfigurationProperties;

/**
 * Nvwa 自身运营配置（与百炼无关）。
 * <p>
 * 绑定前缀 {@code dawn.nvwa.*}。当前仅管理台简易鉴权 Token。
 */
@ConfigurationProperties(prefix = "dawn.nvwa")
public class NvwaProperties {

    /**
     * 管理台共享口令。请求头必须带 {@code X-Nvwa-Token: <此值>}。
     * 环境变量：{@code NVWA_ADMIN_TOKEN}；默认仅用于本地联调。
     */
    private String adminToken = "dawn-nvwa-dev";

    /** @return 管理台 Token */
    public String getAdminToken() {
        return adminToken;
    }

    /** @param adminToken 管理台 Token */
    public void setAdminToken(String adminToken) {
        this.adminToken = adminToken;
    }
}
