package com.anima.mcp.dubbo;

import com.anima.reality.api.AppealService;
import com.anima.reality.api.RideHailService;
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
 * 经 Nacos 引用 reality 的 {@link SuperVipService} 与 {@link AppealService}（不用 ZK）。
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

            ReferenceConfig<SuperVipService> vipRef = reference(SuperVipService.class, props, timeout);
            ReferenceConfig<AppealService> appealRef = reference(AppealService.class, props, timeout);
            ReferenceConfig<RideHailService> rideRef = reference(RideHailService.class, props, timeout);

            log.info("[Dubbo] bootstrap → nacos={} timeoutMs={} version={} group={}",
                    props.registryAddress(), timeout, props.getVersion(), props.getGroup());

            DubboBootstrap bootstrap = DubboBootstrap.getInstance();
            bootstrap.application(application)
                    .registry(registry)
                    .reference(vipRef)
                    .reference(appealRef)
                    .reference(rideRef)
                    .start();

            SuperVipService vipApi = vipRef.get();
            AppealService appealApi = appealRef.get();
            RideHailService rideApi = rideRef.get();
            log.info("[Dubbo] bootstrap started, SuperVipService + AppealService + RideHailService proxy ready (reality)");
            return new RealityVipBundle(bootstrap, vipApi, appealApi, rideApi);
        }

        @Bean
        SuperVipService superVipService(RealityVipBundle bundle) {
            return bundle.vipApi();
        }

        @Bean
        AppealService appealService(RealityVipBundle bundle) {
            return bundle.appealApi();
        }

        @Bean
        RideHailService rideHailService(RealityVipBundle bundle) {
            return bundle.rideApi();
        }

        private static <T> ReferenceConfig<T> reference(Class<T> type, DubboProperties props, int timeout) {
            ReferenceConfig<T> reference = new ReferenceConfig<>();
            reference.setInterface(type);
            reference.setCheck(false);
            reference.setTimeout(timeout);
            if (props.getVersion() != null && !props.getVersion().isBlank()) {
                reference.setVersion(props.getVersion());
            }
            if (props.getGroup() != null && !props.getGroup().isBlank()) {
                reference.setGroup(props.getGroup());
            }
            return reference;
        }
    }

    static final class RealityVipBundle implements DisposableBean {
        private final DubboBootstrap bootstrap;
        private final SuperVipService vipApi;
        private final AppealService appealApi;
        private final RideHailService rideApi;

        RealityVipBundle(DubboBootstrap bootstrap, SuperVipService vipApi, AppealService appealApi,
                         RideHailService rideApi) {
            this.bootstrap = bootstrap;
            this.vipApi = vipApi;
            this.appealApi = appealApi;
            this.rideApi = rideApi;
        }

        SuperVipService vipApi() {
            return vipApi;
        }

        AppealService appealApi() {
            return appealApi;
        }

        RideHailService rideApi() {
            return rideApi;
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
