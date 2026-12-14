package com.anima.vault;

import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;

/**
 * Vault 运营后台启动入口。
 * <p>
 * 职责：拉起 Spring Boot 容器（Web + JDBC + 配置），对外提供知识库/记忆运营 HTTP API。
 * 不承载对话编排；对话由 brain 负责。默认端口见 {@code application.yml}（8090）。
 */
@SpringBootApplication
public class VaultApplication {

    /**
     * JVM 入口。等价于 {@code java -jar vault.jar} / {@code mvn spring-boot:run}。
     *
     * @param args 命令行参数（一般为空；可用 {@code --server.port=} 覆盖端口）
     */
    public static void main(String[] args) {
        SpringApplication.run(VaultApplication.class, args);
    }
}
