package com.anima.vault.bailian;

import com.anima.vault.config.BailianProperties;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.http.MediaType;
import org.springframework.stereotype.Component;
import org.springframework.web.client.RestClient;

import java.util.HashMap;
import java.util.List;
import java.util.Map;

/**
 * 百炼「原生记忆库」HTTP 客户端。
 * <p>
 * 能力：{@link #search} 试检索、{@link #add} 运营补录、{@link #deleteNode} 删节点。
 * 与文档知识库不同：按 {@code user_id} 隔离个人事实；用记忆库专用 Key。
 * <p>
 * 注意：delete 走 {@code dashscope.aliyuncs.com}，add/search 走 workspace MAAS 子域。
 */
@Component
public class BailianMemoryClient {

    private static final Logger log = LoggerFactory.getLogger(BailianMemoryClient.class);

    /** 百炼配置（含 memoryApiKey / memoryLibraryId） */
    private final BailianProperties props;

    /** RestClient 建造器 */
    private final RestClient.Builder restClientBuilder;

    /** JSON 编解码 */
    private final ObjectMapper mapper;

    /**
     * @param props              百炼配置
     * @param restClientBuilder  RestClient 建造器
     * @param mapper             ObjectMapper
     */
    public BailianMemoryClient(
            BailianProperties props,
            RestClient.Builder restClientBuilder,
            ObjectMapper mapper) {
        this.props = props;
        this.restClientBuilder = restClientBuilder;
        this.mapper = mapper;
    }

    /**
     * 本地是否配齐记忆库调用条件（不 ping 远端）。
     *
     * @return workspace、真实记忆 Key、libraryId 都具备时为 true
     */
    public boolean configured() {
        String key = props.getMemoryApiKey() == null ? "" : props.getMemoryApiKey().trim();
        return notBlank(props.getWorkspaceId())
                && notBlank(key)
                && !"sk-xxx".equals(key)
                && !"sk-yyy".equals(key)
                && notBlank(props.getMemoryLibraryId());
    }

    /**
     * 按用户 + 查询语义检索记忆节点。
     *
     * @param userId Anima 用户 ID 字符串（与 brain 写入时同一套隔离键）
     * @param query  检索文本
     * @return 百炼原始 JSON（含 memory_nodes）
     * @throws IllegalStateException 未配置或 HTTP 失败
     */
    public JsonNode search(String userId, String query) {
        requireConfigured();
        String bailianUid = toBailianUserId(userId);
        Map<String, Object> body = new HashMap<>();
        body.put("user_id", bailianUid);
        body.put("memory_library_id", props.getMemoryLibraryId().trim());
        // 官方 search 要求 messages，而不是单纯 query 字段
        body.put("messages", List.of(Map.of("role", "user", "content", query)));
        body.put("top_k", props.getMemoryTopK());
        body.put("min_score", props.getMemoryMinScore());
        body.put("plan_version", "pro");
        log.info("[记忆] → search | user_id={} | bailian_uid={} | query={}", userId, bailianUid, query);
        JsonNode result = postJson(
                props.maasBaseUrl() + "/api/v2/apps/memory/memory_nodes/search",
                props.getMemoryApiKey(),
                body);
        log.info("[记忆] ← search | ok");
        return result;
    }

    /**
     * 写入记忆：可传自定义正文，和/或对话 messages（至少一种）。
     *
     * @param userId        用户 ID 字符串
     * @param customContent 直接保存的文本（运营补录常用）；可空
     * @param messages      对话列表，百炼可抽取事实；可空
     * @return 百炼原始响应
     * @throws IllegalStateException 未配置或 HTTP 失败
     */
    public JsonNode add(String userId, String customContent, List<Map<String, String>> messages) {
        requireConfigured();
        String bailianUid = toBailianUserId(userId);
        Map<String, Object> body = new HashMap<>();
        body.put("user_id", bailianUid);
        body.put("memory_library_id", props.getMemoryLibraryId().trim());
        if (customContent != null && !customContent.isBlank()) {
            body.put("custom_content", customContent);
        }
        if (messages != null && !messages.isEmpty()) {
            body.put("messages", messages);
        }
        log.info("[记忆] → add | user_id={} | bailian_uid={}", userId, bailianUid);
        JsonNode result = postJson(
                props.maasBaseUrl() + "/api/v2/apps/memory/add",
                props.getMemoryApiKey(),
                body);
        log.info("[记忆] ← add | ok");
        return result;
    }

    /**
     * 按节点 ID 删除一条记忆（不可恢复）。
     * <p>
     * Host 为 dashscope 网关；library_id 放 query。
     *
     * @param memoryNodeId 记忆节点 ID（search 结果里的 memory_node_id）
     * @throws IllegalStateException 未配置或 HTTP 失败
     */
    public void deleteNode(String memoryNodeId) {
        requireConfigured();
        String url = "https://dashscope.aliyuncs.com/api/v2/apps/memory/memory_nodes/"
                + memoryNodeId
                + "?memory_library_id="
                + props.getMemoryLibraryId().trim();
        log.info("[记忆] → delete | nodeId={}", memoryNodeId);
        restClientBuilder.build()
                .delete()
                .uri(url)
                .header("Authorization", "Bearer " + props.getMemoryApiKey().trim())
                .retrieve()
                .toBodilessEntity();
        log.info("[记忆] ← delete | ok");
    }

    /** 未配置则抛异常。 */
    private void requireConfigured() {
        if (!configured()) {
            throw new IllegalStateException("Bailian Memory not configured");
        }
    }

    /**
     * 统一 JSON POST（Bearer，记忆库 Key）。
     *
     * @param url    完整 URL
     * @param apiKey 记忆库 Key
     * @param body   请求体对象
     * @return 响应 JsonNode
     */
    private JsonNode postJson(String url, String apiKey, Object body) {
        try {
            String json = mapper.writeValueAsString(body);
            String resp = restClientBuilder.build()
                    .post()
                    .uri(url)
                    .contentType(MediaType.APPLICATION_JSON)
                    .header("Authorization", "Bearer " + apiKey.trim())
                    .body(json)
                    .retrieve()
                    .body(String.class);
            return mapper.readTree(resp == null ? "{}" : resp);
        } catch (Exception e) {
            throw new IllegalStateException("Bailian memory HTTP failed: " + e.getMessage(), e);
        }
    }

    /**
     * 规范化百炼记忆隔离键。
     * <p>
     * 正式应传 brain {@code user.userid}（UUID，36 字符）。
     * 官方要求长度 4~64；若误传短数字主键，加 {@code anima_} 兜底。
     *
     * @param userId 运营台填的 userid / UUID
     * @return 规范化后的百炼 user_id
     */
    static String toBailianUserId(String userId) {
        String raw = userId == null ? "" : userId.trim();
        if (raw.length() >= 4) {
            return raw;
        }
        return "anima_" + raw;
    }

    /** @return 非 null 且非空白 */
    private static boolean notBlank(String s) {
        return s != null && !s.isBlank();
    }
}
