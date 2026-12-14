package com.anima.vault.web;

import com.anima.vault.bailian.BailianMemoryClient;
import com.fasterxml.jackson.databind.JsonNode;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

import java.util.HashMap;
import java.util.List;
import java.util.Map;

/**
 * 用户记忆运营 HTTP 接口（供 vault-web 调用）。
 * <p>
 * 路径前缀 {@code /api/memory}。直接委托 {@link BailianMemoryClient}，不落本地记忆表
 * （记忆真源在百炼记忆库）。
 */
@RestController
@RequestMapping("/api/memory")
public class MemoryController {

    private static final Logger log = LoggerFactory.getLogger(MemoryController.class);

    /** 百炼记忆库客户端 */
    private final BailianMemoryClient memoryClient;

    /**
     * @param memoryClient 注入的记忆客户端
     */
    public MemoryController(BailianMemoryClient memoryClient) {
        this.memoryClient = memoryClient;
    }

    /**
     * 记忆试检索。
     * <p>
     * {@code POST /api/memory/search}，JSON：{@code user_id}、{@code query} 必填。
     *
     * @param body 请求体
     * @return {ok:true, raw:...} 或参数错误时 ok=false
     */
    @PostMapping("/search")
    public Map<String, Object> search(@RequestBody Map<String, Object> body) {
        String userId = str(body.get("user_id"));
        String query = str(body.get("query"));
        log.info("[API] → in | POST /api/memory/search | user_id={} | query={}", userId, query);
        if (userId.isBlank() || query.isBlank()) {
            log.warn("[API] ← out | POST /api/memory/search | error=user_id and query required");
            return Map.of("ok", false, "error", "user_id and query required");
        }
        JsonNode raw = memoryClient.search(userId, query);
        Map<String, Object> out = new HashMap<>();
        out.put("ok", true);
        out.put("raw", raw);
        log.info("[API] ← out | POST /api/memory/search | ok=true");
        return out;
    }

    /**
     * 运营补录记忆。
     * <p>
     * {@code POST /api/memory/add}，JSON：
     * {@code user_id} 必填；{@code custom_content} 和/或 {@code messages} 至少一种。
     *
     * @param body 请求体
     * @return {ok:true, raw:...}
     */
    @SuppressWarnings("unchecked")
    @PostMapping("/add")
    public Map<String, Object> add(@RequestBody Map<String, Object> body) {
        String userId = str(body.get("user_id"));
        String custom = str(body.get("custom_content"));
        List<Map<String, String>> messages = null;
        Object msgs = body.get("messages");
        // 前端一般不传 messages，只传 custom_content；保留扩展口
        if (msgs instanceof List) {
            messages = (List<Map<String, String>>) msgs;
        }
        log.info("[API] → in | POST /api/memory/add | user_id={} | customLen={} | hasMessages={}",
                userId,
                custom == null ? 0 : custom.length(),
                messages != null && !messages.isEmpty());
        if (userId.isBlank()) {
            log.warn("[API] ← out | POST /api/memory/add | error=user_id required");
            return Map.of("ok", false, "error", "user_id required");
        }
        JsonNode raw = memoryClient.add(userId, custom, messages);
        Map<String, Object> out = new HashMap<>();
        out.put("ok", true);
        out.put("raw", raw);
        log.info("[API] ← out | POST /api/memory/add | ok=true");
        return out;
    }

    /**
     * 删除一条记忆节点。
     * <p>
     * {@code DELETE /api/memory/nodes/{id}}，id 为 memory_node_id。
     *
     * @param id 记忆节点 ID
     * @return {ok:true}
     */
    @DeleteMapping("/nodes/{id}")
    public Map<String, Object> delete(@PathVariable("id") String id) {
        log.info("[API] → in | DELETE /api/memory/nodes/{}", id);
        memoryClient.deleteNode(id);
        log.info("[API] ← out | DELETE /api/memory/nodes/{} | ok=true", id);
        return Map.of("ok", true);
    }

    /**
     * 把任意 Object 安全转成字符串；null → ""。
     *
     * @param o 任意对象
     * @return 字符串
     */
    private static String str(Object o) {
        return o == null ? "" : String.valueOf(o);
    }
}
