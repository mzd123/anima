package com.dawn.nvwa.config;

import jakarta.servlet.FilterChain;
import jakarta.servlet.ServletException;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.core.Ordered;
import org.springframework.core.annotation.Order;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Component;
import org.springframework.web.filter.OncePerRequestFilter;

import java.io.IOException;

/**
 * 运营 API 简易鉴权过滤器。
 * <p>
 * 校验请求头 {@code X-Nvwa-Token} 是否等于配置的 {@link NvwaProperties#getAdminToken()}。
 * 不通过则直接 401 JSON，不进入 Controller。
 * <p>
 * 跳过：{@code /actuator/**}（健康检查）、{@code OPTIONS}（CORS 预检）。
 */
@Component
@Order(Ordered.HIGHEST_PRECEDENCE + 20) // 晚于 RequestLoggingFilter，鉴权日志已带 traceId
public class AdminAuthFilter extends OncePerRequestFilter {

    private static final Logger log = LoggerFactory.getLogger(AdminAuthFilter.class);

    /** Nvwa 本地配置（含 adminToken） */
    private final NvwaProperties nvwaProperties;

    /**
     * @param nvwaProperties Spring 注入的运营配置
     */
    public AdminAuthFilter(NvwaProperties nvwaProperties) {
        this.nvwaProperties = nvwaProperties;
    }

    /**
     * 是否跳过本过滤器。
     *
     * @param request 当前请求
     * @return true 表示不鉴权，直接放行
     */
    @Override
    protected boolean shouldNotFilter(HttpServletRequest request) {
        String path = request.getRequestURI();
        return path.startsWith("/actuator") || "OPTIONS".equalsIgnoreCase(request.getMethod());
    }

    /**
     * 比对 Token；失败写 401，成功继续 FilterChain。
     *
     * @param request     当前请求
     * @param response    当前响应
     * @param filterChain 过滤器链
     */
    @Override
    protected void doFilterInternal(
            HttpServletRequest request,
            HttpServletResponse response,
            FilterChain filterChain) throws ServletException, IOException {
        // 前端 nvwa-web 在每个请求里带此 Header
        String token = request.getHeader("X-Nvwa-Token");
        String expected = nvwaProperties.getAdminToken();
        if (expected == null || expected.isBlank() || !expected.equals(token)) {
            log.warn("[鉴权] ← deny | method={} | path={}", request.getMethod(), request.getRequestURI());
            response.setStatus(HttpStatus.UNAUTHORIZED.value());
            response.setContentType("application/json;charset=UTF-8");
            response.getWriter().write("{\"ok\":false,\"error\":\"unauthorized\"}");
            return;
        }
        filterChain.doFilter(request, response);
    }
}
