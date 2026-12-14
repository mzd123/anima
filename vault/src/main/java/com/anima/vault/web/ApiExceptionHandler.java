package com.anima.vault.web;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.http.HttpStatus;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.ResponseStatus;
import org.springframework.web.bind.annotation.RestControllerAdvice;

import java.util.Map;

/**
 * 全局异常转 JSON，保证前端拿到统一的 {@code {ok:false, error:"..."}} 形状。
 * <p>
 * <ul>
 *   <li>{@link IllegalArgumentException} → 400 参数问题（如未传文件）</li>
 *   <li>{@link IllegalStateException} → 502 上游/配置问题（百炼未配、HTTP 失败等）</li>
 *   <li>其它 {@link Exception} → 500</li>
 * </ul>
 */
@RestControllerAdvice
public class ApiExceptionHandler {

    private static final Logger log = LoggerFactory.getLogger(ApiExceptionHandler.class);

    /**
     * 客户端参数错误。
     *
     * @param e 非法参数异常
     * @return 错误 JSON
     */
    @ExceptionHandler(IllegalArgumentException.class)
    @ResponseStatus(HttpStatus.BAD_REQUEST)
    public Map<String, Object> badRequest(IllegalArgumentException e) {
        log.warn("[异常] 400 | {}", e.getMessage());
        return Map.of("ok", false, "error", e.getMessage() == null ? "bad request" : e.getMessage());
    }

    /**
     * 配置缺失或百炼上游失败（服务侧状态不对）。
     *
     * @param e 非法状态异常
     * @return 错误 JSON
     */
    @ExceptionHandler(IllegalStateException.class)
    @ResponseStatus(HttpStatus.BAD_GATEWAY)
    public Map<String, Object> upstream(IllegalStateException e) {
        log.error("[异常] 502 | {}", e.getMessage());
        return Map.of("ok", false, "error", e.getMessage() == null ? "upstream error" : e.getMessage());
    }

    /**
     * 兜底：未分类异常。
     *
     * @param e 任意异常
     * @return 错误 JSON
     */
    @ExceptionHandler(Exception.class)
    @ResponseStatus(HttpStatus.INTERNAL_SERVER_ERROR)
    public Map<String, Object> other(Exception e) {
        log.error("[异常] 500 | {}", e.getMessage(), e);
        return Map.of("ok", false, "error", e.getMessage() == null ? "error" : e.getMessage());
    }
}
