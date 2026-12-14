package com.anima.mcp.tools;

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

    /**
     * 本地 FAQ 演示已降级：正式知识由 brain 百炼文档知识库 Retrieve 注入。
     * 本工具仅保留联调/兼容；勿当作生产知识源。
     */
    private static final Map<String, String> FAQ_DEMO = Map.of(
            "anima", "【演示 FAQ】Anima 单体仓库：brain / limbs / senses / nvwa。正式 FAQ 请走百炼知识库。",
            "mcp", "【演示 FAQ】MCP 用于把业务工具暴露给 Agent。正式知识请走百炼知识库。",
            "sse", "【演示 FAQ】SSE 推送增量 token。正式知识请走百炼知识库。"
    );

    /**
     * 演示用知识检索（已降级）。生产路径：brain → 百炼 KB Retrieve。
     */
    @Tool(name = "searchKnowledge",
            description = "【演示/联调】本地 FAQ 占位；正式知识由 brain 百炼知识库注入，一般无需调用")
    public String searchKnowledge(
            @ToolParam(description = "用户查询文本") String query) {
        log.info("[工具] → in | name=searchKnowledge | query={} | note=deprecated-demo", query);
        String result;
        if (query == null || query.isBlank()) {
            result = "未命中。正式知识请依赖对话前百炼知识库召回，或在 nvwa 上传文档。";
        } else {
            String q = query.toLowerCase(Locale.ROOT);
            result = "本地演示 FAQ 无精确命中。正式知识请走百炼知识库（nvwa 上传 / brain Retrieve）。";
            for (Map.Entry<String, String> e : FAQ_DEMO.entrySet()) {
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
