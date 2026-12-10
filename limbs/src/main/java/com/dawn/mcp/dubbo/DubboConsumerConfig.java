package com.dawn.mcp.dubbo;

import com.caocao.driver.beacon.api.DriverVipApi;
import org.apache.dubbo.config.ApplicationConfig;
import org.apache.dubbo.config.ConfigCenterConfig;
import org.apache.dubbo.config.MetadataReportConfig;
import org.apache.dubbo.config.ReferenceConfig;
import org.apache.dubbo.config.RegistryConfig;
import org.apache.dubbo.config.bootstrap.DubboBootstrap;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.DisposableBean;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.boot.context.properties.EnableConfigurationProperties;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;

/**
 * 仅在 {@code limbs.dubbo.enabled=true} 时用编程式 API 连 ZK、引用 DriverVipApi。
 * <p>
 * 不用 {@code @EnableDubbo}：Dubbo 3.1.x Spring 集成依赖已删除的 Spring 5 API，与 Boot 3 冲突。
 */
@Configuration
@EnableConfigurationProperties(DubboProperties.class)
public class DubboConsumerConfig {

    private static final Logger log = LoggerFactory.getLogger(DubboConsumerConfig.class);

    @Configuration
    @ConditionalOnProperty(prefix = "limbs.dubbo", name = "enabled", havingValue = "true")
    static class Enabled {

        @Bean
        DubboDriverVipBundle dubboDriverVipBundle(DubboProperties props) {
            String zk = props.getZkAddress() == null ? "" : props.getZkAddress().trim();
            if (zk.isEmpty()) {
                throw new IllegalStateException(
                        "limbs.dubbo.enabled=true 但未配置 LIMBS_DUBBO_ZK（limbs/.env）");
            }

            // ZK 3.4 + 纯 IP：反查 PTR 失败会报 unresolved；消费端不需要 SASL
            System.setProperty("zookeeper.sasl.client", "false");

            ApplicationConfig application = new ApplicationConfig("limbs-consumer");
            application.setQosEnable(false);

            String zkUrl = "zookeeper://" + zk;

            RegistryConfig registry = new RegistryConfig();
            registry.setAddress(zkUrl);
            registry.setCheck(false);
            registry.setSimplified(true);

            // 默认会把 registry 当地址当 config-center 且 check=true，DNS/短暂抖动会直接炸启动
            ConfigCenterConfig configCenter = new ConfigCenterConfig();
            configCenter.setAddress(zkUrl);
            configCenter.setCheck(false);

            MetadataReportConfig metadataReport = new MetadataReportConfig();
            metadataReport.setAddress(zkUrl);
            metadataReport.setCheck(false);

            ReferenceConfig<DriverVipApi> reference = new ReferenceConfig<>();
            reference.setInterface(DriverVipApi.class);
            reference.setCheck(false);
            if (props.getTimeoutMs() > 0) {
                reference.setTimeout(props.getTimeoutMs());
            }
            if (props.getVersion() != null && !props.getVersion().isBlank()) {
                reference.setVersion(props.getVersion().trim());
            }
            if (props.getGroup() != null && !props.getGroup().isBlank()) {
                reference.setGroup(props.getGroup().trim());
            }

            log.info("[Dubbo] bootstrap → zk={} timeoutMs={} version={} group={}",
                    zk, props.getTimeoutMs(), props.getVersion(), props.getGroup());

            DubboBootstrap bootstrap = DubboBootstrap.getInstance();
            bootstrap
                    .application(application)
                    .registry(registry)
                    .configCenter(configCenter)
                    .metadataReport(metadataReport)
                    .reference(reference)
                    .start();

            DriverVipApi api = reference.get();
            log.info("[Dubbo] bootstrap started, DriverVipApi proxy ready");
            return new DubboDriverVipBundle(bootstrap, api);
        }

        @Bean
        DriverVipApi driverVipApi(DubboDriverVipBundle bundle) {
            return bundle.api();
        }
    }

    /** 持有 bootstrap + 代理，容器销毁时 stop。 */
    static final class DubboDriverVipBundle implements DisposableBean {
        private final DubboBootstrap bootstrap;
        private final DriverVipApi api;

        DubboDriverVipBundle(DubboBootstrap bootstrap, DriverVipApi api) {
            this.bootstrap = bootstrap;
            this.api = api;
        }

        DriverVipApi api() {
            return api;
        }

        @Override
        public void destroy() {
            try {
                bootstrap.stop();
            } catch (Exception e) {
                log.warn("[Dubbo] bootstrap stop: {}", e.toString());
            }
        }
    }
}
