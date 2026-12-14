package com.anima.vault.config;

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
 * 校验请求头 {@code X-Vault-Token} 是否等于配置的 {@link VaultProperties#getAdminToken()}。
 * 不通过则直接 401 JSON，不进入 Controller。
 * <p>
 * 跳过：{@code /actuator/**}（健康检查）、{@code OPTIONS}（CORS 预检）。
 */
@Component
@Order(Ordered.HIGHEST_PRECEDENCE + 20) // 晚于 RequestLoggingFilter，鉴权日志已带 traceId
public class AdminAuthFilter extends OncePerRequestFilter {

    private static final Logger log = LoggerFactory.getLogger(AdminAuthFilter.class);

    /** Vault 本地配置（含 adminToken） */
    private final VaultProperties vaultProperties;

    /**
     * @param vaultProperties Spring 注入的运营配置
     */
    public AdminAuthFilter(VaultProperties vaultProperties) {
        this.vaultProperties = vaultProperties;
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
        // 前端 vault-web 在每个请求里带此 Header
        String token = request.getHeader("X-Vault-Token");
        String expected = vaultProperties.getAdminToken();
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
