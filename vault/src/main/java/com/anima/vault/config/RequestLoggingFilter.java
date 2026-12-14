package com.anima.vault.config;

import jakarta.servlet.FilterChain;
import jakarta.servlet.ServletException;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import org.slf4j.MDC;
import org.springframework.core.Ordered;
import org.springframework.core.annotation.Order;
import org.springframework.stereotype.Component;
import org.springframework.web.filter.OncePerRequestFilter;

import java.io.IOException;
import java.util.UUID;

/**
 * 与 limbs 一致：绑定 TraceId 到 MDC，供 logback {@code %X{traceId}} 输出。
 * <p>
 * Header {@code X-Trace-Id}（或 {@code X-Request-Id}）有则沿用，无则生成 16 位 hex。
 * 响应写回 {@code X-Trace-Id}，便于与 vault-web / 其它服务串联。
 */
@Component
@Order(Ordered.HIGHEST_PRECEDENCE + 10)
public class RequestLoggingFilter extends OncePerRequestFilter {

    /** 请求/响应 Trace 头名（与 limbs / brain 约定一致） */
    public static final String TRACE_HEADER = "X-Trace-Id";

    /** MDC 键名，对应 logback pattern 里的 %X{traceId} */
    public static final String MDC_KEY = "traceId";

    @Override
    protected void doFilterInternal(
            HttpServletRequest request,
            HttpServletResponse response,
            FilterChain filterChain
    ) throws ServletException, IOException {
        String uri = request.getRequestURI();
        // 健康检查与图标不灌 MDC，减少噪音
        if ("/actuator/health".equals(uri) || "/favicon.ico".equals(uri)) {
            filterChain.doFilter(request, response);
            return;
        }

        String incoming = firstNonBlank(
                request.getHeader(TRACE_HEADER),
                request.getHeader("X-Request-Id")
        );
        String traceId = (incoming != null && !incoming.isBlank())
                ? incoming.trim()
                : UUID.randomUUID().toString().replace("-", "").substring(0, 16);

        MDC.put(MDC_KEY, traceId);
        response.setHeader(TRACE_HEADER, traceId);
        try {
            filterChain.doFilter(request, response);
        } finally {
            MDC.remove(MDC_KEY);
        }
    }

    /** 取第一个非空字符串；都空则 null */
    private static String firstNonBlank(String a, String b) {
        if (a != null && !a.isBlank()) {
            return a;
        }
        if (b != null && !b.isBlank()) {
            return b;
        }
        return null;
    }
}
