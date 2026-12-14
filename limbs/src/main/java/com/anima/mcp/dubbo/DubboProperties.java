package com.anima.mcp.dubbo;

import org.springframework.boot.context.properties.ConfigurationProperties;

/**
 * limbs Dubbo 消费端（Nacos）。未启用时不引用 reality。
 */
@ConfigurationProperties(prefix = "limbs.dubbo")
public class DubboProperties {

    /** 是否启用 Dubbo 消费 reality.SuperVipService */
    private boolean enabled = true;

    /** Nacos 地址 host:port 或 nacos://host:port */
    private String nacosAddress = "127.0.0.1:8848";

    private int timeoutMs = 5000;

    private String version = "";

    private String group = "";

    public boolean isEnabled() {
        return enabled;
    }

    public void setEnabled(boolean enabled) {
        this.enabled = enabled;
    }

    public String getNacosAddress() {
        return nacosAddress;
    }

    public void setNacosAddress(String nacosAddress) {
        this.nacosAddress = nacosAddress == null ? "" : nacosAddress;
    }

    public String registryAddress() {
        String raw = nacosAddress == null ? "" : nacosAddress.trim();
        if (raw.isEmpty()) {
            return "nacos://127.0.0.1:8848";
        }
        if (raw.startsWith("nacos://")) {
            return raw;
        }
        return "nacos://" + raw;
    }

    public int getTimeoutMs() {
        return timeoutMs;
    }

    public void setTimeoutMs(int timeoutMs) {
        this.timeoutMs = timeoutMs;
    }

    public String getVersion() {
        return version;
    }

    public void setVersion(String version) {
        this.version = version == null ? "" : version;
    }

    public String getGroup() {
        return group;
    }

    public void setGroup(String group) {
        this.group = group == null ? "" : group;
    }
}
