package com.anima.vault.config;

import org.springframework.boot.context.properties.EnableConfigurationProperties;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.web.client.RestClient;
import org.springframework.web.servlet.config.annotation.CorsRegistry;
import org.springframework.web.servlet.config.annotation.WebMvcConfigurer;

/**
 * Spring 基础设施配置：启用配置类、提供 RestClient、放行 vault-web 跨域。
 */
@Configuration
@EnableConfigurationProperties({BailianProperties.class, VaultProperties.class})
public class AppConfig {

    /**
     * 创建可注入的 {@link RestClient.Builder}，供百炼 HTTP 客户端拼装请求。
     * <p>
     * 每次 {@code build()} 得到独立 RestClient 实例，避免共享可变状态。
     *
     * @return RestClient 建造器 Bean
     */
    @Bean
    RestClient.Builder restClientBuilder() {
        return RestClient.builder();
    }

    /**
     * CORS：仅允许本地 vault-web（5174）访问 {@code /api/**}。
     * OPTIONS 预检也需放行，鉴权过滤器里对 OPTIONS 做了跳过。
     *
     * @return WebMvcConfigurer Bean
     */
    @Bean
    WebMvcConfigurer corsConfigurer() {
        return new WebMvcConfigurer() {
            @Override
            public void addCorsMappings(CorsRegistry registry) {
                registry.addMapping("/api/**")
                        .allowedOrigins("http://127.0.0.1:5174", "http://localhost:5174")
                        .allowedMethods("*")
                        .allowedHeaders("*");
            }
        };
    }
}
