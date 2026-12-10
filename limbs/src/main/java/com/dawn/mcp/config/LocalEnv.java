package com.dawn.mcp.config;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;
import java.util.Map;

/**
 * 加载本机 {@code limbs/.env}（与 brain/nvwa 同模式，不进 git）。
 * <p>
 * 已存在的环境变量优先；其余写入 system property。已知键会映射到
 * {@code limbs.dubbo.*}，供 {@code @ConfigurationProperties} 绑定；未出现的键不写，不管。
 */
public final class LocalEnv {

    /** .env 键 → Spring 配置键（只映射列出的；没有就不设） */
    private static final Map<String, String> TO_SPRING = Map.of(
            "LIMBS_DUBBO_ENABLED", "limbs.dubbo.enabled",
            "LIMBS_DUBBO_ZK", "limbs.dubbo.zk-address",
            "LIMBS_DUBBO_TIMEOUT_MS", "limbs.dubbo.timeout-ms",
            "LIMBS_DUBBO_VERSION", "limbs.dubbo.version",
            "LIMBS_DUBBO_GROUP", "limbs.dubbo.group"
    );

    private LocalEnv() {
    }

    public static void load() {
        Path env = resolveEnvFile();
        if (env == null) {
            return;
        }
        try {
            List<String> lines = Files.readAllLines(env, StandardCharsets.UTF_8);
            for (String raw : lines) {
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
                    putIfAbsent(springKey, value);
                }
            }
            System.out.println("[limbs] env from " + env.toAbsolutePath().normalize());
        } catch (IOException e) {
            System.err.println("[limbs] failed to read " + env + ": " + e.getMessage());
        }
    }

    private static void putIfAbsent(String key, String value) {
        if (System.getenv(key) != null) {
            return;
        }
        if (System.getProperty(key) != null) {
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
        Path underLimbs = cwd.resolve("limbs").resolve(".env");
        if (Files.isRegularFile(underLimbs)) {
            return underLimbs;
        }
        return null;
    }
}
