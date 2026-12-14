package com.anima.reality.config;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Map;

/**
 * 加载本机 {@code reality/.env}；映射 Nacos / Dubbo / DataSource 相关键。
 */
public final class LocalEnv {

    private static final Map<String, String> TO_SPRING = Map.of(
            "REALITY_NACOS", "dubbo.registry.address",
            "REALITY_DUBBO_PORT", "dubbo.protocol.port",
            "SERVER_PORT", "server.port",
            "REALITY_DB_URL", "spring.datasource.url",
            "REALITY_DB_USER", "spring.datasource.username",
            "REALITY_DB_PASSWORD", "spring.datasource.password"
    );

    private LocalEnv() {
    }

    public static void load() {
        Path env = resolveEnvFile();
        if (env == null) {
            return;
        }
        try {
            for (String raw : Files.readAllLines(env, StandardCharsets.UTF_8)) {
                String line = raw.trim();
                if (line.isEmpty() || line.startsWith("#")) {
                    continue;
                }
                int eq = line.indexOf('=');
                if (eq <= 0) {
                    continue;
                }
                String key = line.substring(0, eq).trim();
                String value = stripQuotes(line.substring(eq + 1).trim());
                putIfAbsent(key, value);
                String springKey = TO_SPRING.get(key);
                if (springKey != null) {
                    if ("REALITY_NACOS".equals(key) && !value.startsWith("nacos://")) {
                        value = "nacos://" + value;
                    }
                    putIfAbsent(springKey, value);
                }
            }
            System.out.println("[reality] env from " + env.toAbsolutePath().normalize());
        } catch (IOException e) {
            System.err.println("[reality] failed to read " + env + ": " + e.getMessage());
        }
    }

    private static void putIfAbsent(String key, String value) {
        if (System.getenv(key) != null || System.getProperty(key) != null) {
            return;
        }
        System.setProperty(key, value);
    }

    private static String stripQuotes(String value) {
        if (value.length() >= 2
                && ((value.startsWith("\"") && value.endsWith("\""))
                || (value.startsWith("'") && value.endsWith("'")))) {
            return value.substring(1, value.length() - 1);
        }
        return value;
    }

    private static Path resolveEnvFile() {
        Path cwd = Path.of("").toAbsolutePath().normalize();
        Path direct = cwd.resolve(".env");
        if (Files.isRegularFile(direct)) {
            return direct;
        }
        Path under = cwd.resolve("reality").resolve(".env");
        if (Files.isRegularFile(under)) {
            return under;
        }
        return null;
    }
}
