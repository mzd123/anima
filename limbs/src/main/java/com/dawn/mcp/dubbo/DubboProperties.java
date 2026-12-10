package com.dawn.mcp.dubbo;

import org.springframework.boot.context.properties.ConfigurationProperties;

/**
 * limbs Dubbo 消费端开关与引用参数。
 * <p>
 * 只从本机 {@code .env} / 环境变量绑定；未配置时 {@code enabled=false}，不连 ZK。
 */
@ConfigurationProperties(prefix = "limbs.dubbo")
public class DubboProperties {

    /** 是否启用 Dubbo 消费（连 ZK、注入 DriverVipApi） */
    private boolean enabled;

    /** ZK 地址，形如 host:port */
    private String zkAddress = "";

    /** 引用超时毫秒；未配则 0，启用时由调用方/ConsumerConfig 再兜底 */
    private int timeoutMs;

    /** 服务 version；空表示不限 */
    private String version = "";

    /** 服务 group；空表示默认 */
    private String group = "";

    public boolean isEnabled() {
        return enabled;
    }

    public void setEnabled(boolean enabled) {
        this.enabled = enabled;
    }

    public String getZkAddress() {
        return zkAddress;
    }

    public void setZkAddress(String zkAddress) {
        this.zkAddress = zkAddress == null ? "" : zkAddress;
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
