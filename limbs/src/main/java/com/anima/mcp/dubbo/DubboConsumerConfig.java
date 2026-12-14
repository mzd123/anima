package com.anima.mcp.dubbo;

import com.anima.reality.api.SuperVipService;
import org.apache.dubbo.config.ApplicationConfig;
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
 * 经 Nacos 引用 reality 的 {@link SuperVipService}（不用 ZK）。
 */
@Configuration
@EnableConfigurationProperties(DubboProperties.class)
public class DubboConsumerConfig {

    private static final Logger log = LoggerFactory.getLogger(DubboConsumerConfig.class);

    @Configuration
    @ConditionalOnProperty(prefix = "limbs.dubbo", name = "enabled", havingValue = "true", matchIfMissing = true)
    static class Enabled {

        @Bean
        RealityVipBundle realityVipBundle(DubboProperties props) {
            int timeout = props.getTimeoutMs() > 0 ? props.getTimeoutMs() : 5000;
            ApplicationConfig application = new ApplicationConfig("limbs");
            application.setQosEnable(false);

            RegistryConfig registry = new RegistryConfig(props.registryAddress());

            ReferenceConfig<SuperVipService> reference = new ReferenceConfig<>();
            reference.setInterface(SuperVipService.class);
            reference.setCheck(false);
            reference.setTimeout(timeout);
            if (props.getVersion() != null && !props.getVersion().isBlank()) {
                reference.setVersion(props.getVersion());
            }
            if (props.getGroup() != null && !props.getGroup().isBlank()) {
                reference.setGroup(props.getGroup());
            }

            log.info("[Dubbo] bootstrap → nacos={} timeoutMs={} version={} group={}",
                    props.registryAddress(), timeout, props.getVersion(), props.getGroup());

            DubboBootstrap bootstrap = DubboBootstrap.getInstance();
            bootstrap.application(application)
                    .registry(registry)
                    .reference(reference)
                    .start();

            SuperVipService api = reference.get();
            log.info("[Dubbo] bootstrap started, SuperVipService proxy ready (reality)");
            return new RealityVipBundle(bootstrap, api);
        }

        @Bean
        SuperVipService superVipService(RealityVipBundle bundle) {
            return bundle.api();
        }
    }

    static final class RealityVipBundle implements DisposableBean {
        private final DubboBootstrap bootstrap;
        private final SuperVipService api;

        RealityVipBundle(DubboBootstrap bootstrap, SuperVipService api) {
            this.bootstrap = bootstrap;
            this.api = api;
        }

        SuperVipService api() {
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
