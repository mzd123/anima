package com.dawn.mcp.tools;

import com.dawn.mcp.dubbo.DubboProperties;
import com.dawn.mcp.dubbo.SuperVipClient;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.ai.tool.annotation.Tool;
import org.springframework.ai.tool.annotation.ToolParam;
import org.springframework.stereotype.Component;

/**
 * 司机超级版售卖：预估 → 下单 → 支付，全部走 Dubbo。
 */
@Component
public class ProductPurchaseTools {

    private static final Logger log = LoggerFactory.getLogger(ProductPurchaseTools.class);

    private final SuperVipClient superVipClient;
    private final DubboProperties dubboProperties;

    public ProductPurchaseTools(SuperVipClient superVipClient, DubboProperties dubboProperties) {
        this.superVipClient = superVipClient;
        this.dubboProperties = dubboProperties;
    }

    @Tool(
            name = "estimateProduct",
            description = "超级版可售 SKU 预估。需 driverNo。返回 ok+skus（含 skuId/spuNo/applyOrderToken/cardType/价格）。")
    public String estimateProduct(
            @ToolParam(description = "可省略，固定超级版", required = false) String spuType,
            @ToolParam(description = "司机编号，必填") Long driverNo) {
        log.info("[工具] → in | name=estimateProduct | spuType={} | driverNo={}", spuType, driverNo);
        if (!dubboProperties.isEnabled()) {
            String result = "{\"ok\":false,\"error\":\"dubbo_disabled\"}";
            log.info("[工具] ← out | name=estimateProduct | result={}", result);
            return result;
        }
        if (driverNo == null || driverNo <= 0) {
            String result = "{\"ok\":false,\"error\":\"driver_no_required\","
                    + "\"hint\":\"pass driverNo for DriverVipApi#driverVipHome\"}";
            log.info("[工具] ← out | name=estimateProduct | result={}", result);
            return result;
        }
        String result = superVipClient.estimate(driverNo);
        log.info("[工具] ← out | name=estimateProduct | result={}", result);
        return result;
    }

    @Tool(
            name = "createProductOrder",
            description = "超级版下单（applyOrderByCredit）。需 driverNo + 预估返回的单个 SKU JSON（skuJson）。")
    public String createProductOrder(
            @ToolParam(description = "司机编号") Long driverNo,
            @ToolParam(description = "预估 skus[] 中选中的那一项 JSON 字符串", required = false) String skuJson,
            @ToolParam(description = "可选，仅日志；下单以 skuJson 为准", required = false) String skuId) {
        log.info("[工具] → in | name=createProductOrder | driverNo={} | skuId={} | skuJsonLen={}",
                driverNo, skuId, skuJson == null ? 0 : skuJson.length());
        if (!dubboProperties.isEnabled()) {
            String result = "{\"ok\":false,\"error\":\"dubbo_disabled\"}";
            log.info("[工具] ← out | name=createProductOrder | result={}", result);
            return result;
        }
        if (driverNo == null || driverNo <= 0) {
            String result = "{\"ok\":false,\"error\":\"driver_no_required\"}";
            log.info("[工具] ← out | name=createProductOrder | result={}", result);
            return result;
        }
        if (skuJson == null || skuJson.isBlank()) {
            String result = "{\"ok\":false,\"error\":\"sku_json_required\","
                    + "\"hint\":\"pass skuJson from estimateProduct.skus item\",\"skuId\":\""
                    + (skuId == null ? "" : skuId) + "\"}";
            log.info("[工具] ← out | name=createProductOrder | result={}", result);
            return result;
        }
        String result = superVipClient.createOrder(driverNo, skuJson);
        log.info("[工具] ← out | name=createProductOrder | result={}", result);
        return result;
    }

    @Tool(
            name = "confirmProductPay",
            description = "超级版支付（DriverVipApi#buy）。orderId 为下单返回的 orderId/goodsOrderNo。")
    public String confirmProductPay(
            @ToolParam(description = "订单号（applyOrderByCredit 返回的 orderNo）") String orderId) {
        log.info("[工具] → in | name=confirmProductPay | orderId={}", orderId);
        if (!dubboProperties.isEnabled()) {
            String result = "{\"ok\":false,\"error\":\"dubbo_disabled\"}";
            log.info("[工具] ← out | name=confirmProductPay | result={}", result);
            return result;
        }
        String result = superVipClient.confirmPay(orderId);
        log.info("[工具] ← out | name=confirmProductPay | result={}", result);
        return result;
    }
}
