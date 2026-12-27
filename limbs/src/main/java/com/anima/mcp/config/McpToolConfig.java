package com.anima.mcp.config;

import com.anima.mcp.tools.CaseFixtureTools;
import com.anima.mcp.tools.KnowledgeTools;
import com.anima.mcp.tools.ProductPurchaseTools;
import com.anima.mcp.tools.RideHailTools;
import com.anima.mcp.tools.TripAppealTools;
import com.anima.mcp.tools.WorkplaceRepairTools;
import org.springframework.ai.tool.ToolCallbackProvider;
import org.springframework.ai.tool.method.MethodToolCallbackProvider;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;

@Configuration
public class McpToolConfig {

    @Bean
    public ToolCallbackProvider animaToolCallbackProvider(
            KnowledgeTools knowledgeTools,
            CaseFixtureTools caseFixtureTools,
            WorkplaceRepairTools workplaceRepairTools,
            ProductPurchaseTools productPurchaseTools,
            TripAppealTools tripAppealTools,
            RideHailTools rideHailTools) {
        return MethodToolCallbackProvider.builder()
                .toolObjects(
                        knowledgeTools,
                        caseFixtureTools,
                        workplaceRepairTools,
                        productPurchaseTools,
                        tripAppealTools,
                        rideHailTools)
                .build();
    }
}
