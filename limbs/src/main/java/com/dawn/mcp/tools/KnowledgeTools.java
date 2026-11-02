package com.dawn.mcp.tools;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.ai.tool.annotation.Tool;
import org.springframework.ai.tool.annotation.ToolParam;
import org.springframework.stereotype.Component;

import java.time.Instant;
import java.util.Locale;
import java.util.Map;

/**
 * 领域工具组件：真正的业务逻辑放这里。
 * <p>
 * 暴露方式有两条（同一实现）：
 * <ol>
 *   <li>Spring AI {@code @Tool} → 正式 MCP Server</li>
 *   <li>{@link ToolRestController} REST → 脚手架供 Python brain HTTP 调用</li>
 * </ol>
 * brain 侧包装名：{@code mcp_searchKnowledge} / {@code mcp_echoTime}。
 * <p>
 * 调用链：brain ReAct tool_calls
 * → HTTP POST /api/tools/{name}
 * → 本类方法
 * → 返回字符串再作为 ToolMessage 回灌大模型。
 */
@Component
public class KnowledgeTools {

    private static final Logger log = LoggerFactory.getLogger(KnowledgeTools.class);

    /** 本地 FAQ 小样；正式环境可换成 DB / ES / 向量检索。 */
    private static final Map<String, String> FAQ = Map.of(
            "dawn", "Dawn 是智能问答 Agent 单体仓库，含 Python Agent、Java MCP、Vue H5。",
            "mcp", "MCP（Model Context Protocol）用于把业务工具标准化暴露给大模型 Agent。",
            "sse", "SSE 用于把 Agent 的增量 token 推送到 H5 前端。"
    );

    /**
     * 知识检索。{@code @Tool} 的 name/description 会进工具元数据，供 Agent 选型。
     */
    @Tool(name = "searchKnowledge", description = "根据关键词检索 Dawn 本地 FAQ 知识")
    public String searchKnowledge(
            @ToolParam(description = "用户查询文本") String query) {
        log.info("[工具] → in | name=searchKnowledge | query={}", query);
        String result;
        if (query == null || query.isBlank()) {
            result = "未找到相关知识，请换个问法。";
        } else {
            String q = query.toLowerCase(Locale.ROOT);
            result = "知识库暂无精确命中。可尝试询问 dawn / mcp / sse。";
            for (Map.Entry<String, String> e : FAQ.entrySet()) {
                if (q.contains(e.getKey())) {
                    result = e.getValue();
                    break;
                }
            }
        }
        log.info("[工具] ← out | name=searchKnowledge | result={}",
                result.length() > 120 ? result.substring(0, 120) + "…" : result);
        return result;
    }

    /** 联调用：确认 brain → limbs 网络/调用链是否通。 */
    @Tool(name = "echoTime", description = "返回服务端当前时间，用于联调探测")
    public String echoTime() {
        log.info("[工具] → in | name=echoTime");
        String result = "serverTime=" + Instant.now();
        log.info("[工具] ← out | name=echoTime | result={}", result);
        return result;
    }
}
