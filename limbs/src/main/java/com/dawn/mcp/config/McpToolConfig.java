package com.dawn.mcp.config;

import com.dawn.mcp.tools.CaseFixtureTools;
import com.dawn.mcp.tools.KnowledgeTools;
import com.dawn.mcp.tools.ProductPurchaseTools;
import com.dawn.mcp.tools.WorkplaceRepairTools;
import org.springframework.ai.tool.ToolCallbackProvider;
import org.springframework.ai.tool.method.MethodToolCallbackProvider;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;

@Configuration
public class McpToolConfig {

    @Bean
    public ToolCallbackProvider dawnToolCallbackProvider(
            KnowledgeTools knowledgeTools,
            CaseFixtureTools caseFixtureTools,
            WorkplaceRepairTools workplaceRepairTools,
            ProductPurchaseTools productPurchaseTools) {
        return MethodToolCallbackProvider.builder()
                .toolObjects(
                        knowledgeTools,
                        caseFixtureTools,
                        workplaceRepairTools,
                        productPurchaseTools)
                .build();
    }
}
