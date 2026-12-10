package com.dawn.mcp.dubbo;

import com.caocao.driver.beacon.api.DriverVipApi;
import com.caocao.driver.beacon.dto.cap.ApplyOrderDTO;
import com.caocao.driver.beacon.dto.cap.DriverVipDTO;
import com.caocao.driver.beacon.dto.cap.DriverVipHomeDTO;
import com.caocao.driver.beacon.dto.cap.VipEquityDTO;
import com.caocao.driver.beacon.dto.cap.VipEstimateDTO;
import com.caocao.driver.beacon.dto.cap.VipSkuDTO;
import com.caocao.driver.beacon.dto.dubbo.DriverVipBuyDTO;
import com.caocao.driver.beacon.enums.VipCardTypeEnum;
import com.caocao.driver.beacon.param.cap.DriverVipHomeParam;
import com.caocao.driver.beacon.param.cap.OrderCreateRequestParam;
import com.caocao.driver.beacon.param.dubbo.DriverVipBuyParam;
import com.caocao.driver.beacon.param.dubbo.DriverVipCardEquityInfoParam;
import com.caocao.util.business.core.ResultDTO;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ArrayNode;
import com.fasterxml.jackson.databind.node.ObjectNode;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.stereotype.Component;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.util.ArrayList;
import java.util.Calendar;
import java.util.Date;
import java.util.List;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;

/**
 * 超级版真调用：
 * <ul>
 *   <li>预估 {@code driverVipHome}</li>
 *   <li>下单 {@code applyOrderByCredit}</li>
 *   <li>支付 {@code buy}</li>
 * </ul>
 */
@Component
@ConditionalOnProperty(prefix = "limbs.dubbo", name = "enabled", havingValue = "true")
public class DubboSuperVipClient implements SuperVipClient {

    private static final Logger log = LoggerFactory.getLogger(DubboSuperVipClient.class);

    /** CAP 司机 userType */
    private static final int USER_TYPE_DRIVER = 1;

    private final DriverVipApi driverVipApi;
    private final ObjectMapper objectMapper;

    /** orderNo → 支付所需上下文（下单成功后写入） */
    private final Map<String, PendingPay> pendingPays = new ConcurrentHashMap<>();

    public DubboSuperVipClient(DriverVipApi driverVipApi, ObjectMapper objectMapper) {
        this.driverVipApi = driverVipApi;
        this.objectMapper = objectMapper;
    }

    @Override
    public String estimate(long driverNo) {
        log.info("[Dubbo] → driverVipHome | driverNo={}", driverNo);
        try {
            DriverVipHomeParam param = DriverVipHomeParam.builder().driverNo(driverNo).build();
            ResultDTO<DriverVipHomeDTO> result = driverVipApi.driverVipHome(param);
            if (result == null) {
                return err("null_result", "DriverVipApi returned null", driverNo);
            }
            if (!result.isSuccess()) {
                return err("rpc_not_success", "code=" + result.getCode() + " msg=" + result.getMsg(), driverNo);
            }
            DriverVipHomeDTO home = result.getData();
            if (home == null) {
                return err("empty_data", "ResultDTO.data is null", driverNo);
            }
            VipEstimateDTO estimate = home.getVipEstimateDTO();
            List<VipSkuDTO> skus = estimate == null ? null : estimate.getVipSkuDTOList();
            DriverVipDTO active = home.getDriverVipDTO();

            ObjectNode root = objectMapper.createObjectNode();
            root.put("ok", true);
            root.put("driverNo", driverNo);
            root.put("spuType", "super");
            root.put("source", "dubbo:DriverVipApi#driverVipHome");
            root.put("hasActiveVip", active != null);
            if (active != null) {
                root.set("activeVip", activeVipToJson(active));
            }
            ArrayNode arr = root.putArray("skus");
            // 已有生效中超级版时仍返回 skus 供排查，brain 侧不得据此售卖
            if (skus != null) {
                for (VipSkuDTO sku : skus) {
                    if (sku == null) {
                        continue;
                    }
                    arr.add(skuToJson(sku));
                }
            }
            String json = objectMapper.writeValueAsString(root);
            log.info("[Dubbo] ← driverVipHome | driverNo={} | hasActiveVip={} | skuCount={}",
                    driverNo, active != null, arr.size());
            return json;
        } catch (Exception e) {
            log.warn("[Dubbo] driverVipHome failed | driverNo={} | err={}", driverNo, e.toString());
            return err("dubbo_exception", e.getClass().getSimpleName() + ": " + e.getMessage(), driverNo);
        }
    }

    @Override
    public String createOrder(long driverNo, String skuJson) {
        log.info("[Dubbo] → applyOrderByCredit | driverNo={}", driverNo);
        try {
            JsonNode sku = objectMapper.readTree(skuJson == null ? "{}" : skuJson);
            String skuNo = text(sku, "skuId", "skuNo");
            String spuNo = text(sku, "spuNo");
            String applyOrderToken = text(sku, "applyOrderToken");
            if (skuNo.isEmpty() || spuNo.isEmpty() || applyOrderToken.isEmpty()) {
                return err("bad_sku", "skuId/spuNo/applyOrderToken required", driverNo);
            }

            OrderCreateRequestParam param = OrderCreateRequestParam.builder()
                    .driverNo(driverNo)
                    .userType(USER_TYPE_DRIVER)
                    .skuNo(skuNo)
                    .spuNo(spuNo)
                    .applyOrderToken(applyOrderToken)
                    .build();

            ResultDTO<ApplyOrderDTO> result = driverVipApi.applyOrderByCredit(param);
            if (result == null) {
                return err("null_result", "applyOrderByCredit returned null", driverNo);
            }
            if (!result.isSuccess()) {
                return orderRpcErr(result.getCode(), result.getMsg(), driverNo, skuNo);
            }
            ApplyOrderDTO data = result.getData();
            if (data == null || data.getOrderNo() == null || data.getOrderNo().isBlank()) {
                return err("empty_order", "ApplyOrderDTO.orderNo empty", driverNo);
            }

            Integer cardType = sku.has("cardType") && !sku.get("cardType").isNull()
                    ? sku.get("cardType").asInt()
                    : null;
            int sellingFen = yuanToFen(text(sku, "sellingPrice"));
            if (sellingFen <= 0 && data.getPayPrice() != null) {
                sellingFen = yuanToFen(data.getPayPrice());
            }
            int originalFen = yuanToFen(text(sku, "crossedPrice"));
            if (originalFen <= 0) {
                originalFen = sellingFen;
            }
            int minAdd = parseIntOrZero(text(sku, "minAddIncome"));
            int maxAdd = minAdd;
            Integer firstBuy = sku.has("firstBuyFlag") && !sku.get("firstBuyFlag").isNull()
                    ? sku.get("firstBuyFlag").asInt()
                    : null;

            List<DriverVipCardEquityInfoParam> equities = new ArrayList<>();
            JsonNode eqNode = sku.get("equities");
            if (eqNode != null && eqNode.isArray()) {
                for (JsonNode e : eqNode) {
                    if (e == null || !e.has("equityType")) {
                        continue;
                    }
                    DriverVipCardEquityInfoParam one = new DriverVipCardEquityInfoParam();
                    one.setType(e.get("equityType").asInt());
                    int maxTimes = e.has("maxTimes") && !e.get("maxTimes").isNull()
                            ? e.get("maxTimes").asInt()
                            : 0;
                    one.setMaxTimes(maxTimes);
                    one.setUnlimitedTimesFlag(maxTimes <= 0 ? 1 : 0);
                    equities.add(one);
                }
            }

            PendingPay pending = new PendingPay(
                    driverNo,
                    data.getOrderNo(),
                    applyOrderToken,
                    cardType,
                    sellingFen,
                    originalFen,
                    minAdd,
                    maxAdd,
                    firstBuy,
                    text(sku, "name"),
                    skuNo,
                    equities);
            pendingPays.put(data.getOrderNo(), pending);

            ObjectNode root = objectMapper.createObjectNode();
            root.put("ok", true);
            root.put("orderId", data.getOrderNo());
            root.put("skuId", skuNo);
            root.put("spuNo", spuNo);
            root.put("name", pending.name());
            root.put("price", fenToYuan(sellingFen));
            root.put("payPrice", nullToEmpty(data.getPayPrice()));
            root.put("status", "created");
            root.put("source", "dubbo:DriverVipApi#applyOrderByCredit");
            root.put("driverNo", driverNo);
            if (data.getTimeoutTime() != null) {
                root.put("timeoutTime", data.getTimeoutTime());
            }
            String json = objectMapper.writeValueAsString(root);
            log.info("[Dubbo] ← applyOrderByCredit | orderNo={} | payPrice={}",
                    data.getOrderNo(), data.getPayPrice());
            return json;
        } catch (Exception e) {
            log.warn("[Dubbo] applyOrderByCredit failed | driverNo={} | err={}", driverNo, e.toString());
            return err("dubbo_exception", e.getClass().getSimpleName() + ": " + e.getMessage(), driverNo);
        }
    }

    @Override
    public String confirmPay(String orderNo) {
        String oid = orderNo == null ? "" : orderNo.trim();
        log.info("[Dubbo] → buy | orderNo={}", oid);
        try {
            PendingPay pending = pendingPays.get(oid);
            if (pending == null) {
                return "{\"ok\":false,\"error\":\"order_not_found\",\"orderId\":\"" + oid
                        + "\",\"hint\":\"createProductOrder first in same limbs process\"}";
            }
            if (pending.cardType() == null) {
                return err("bad_pending", "cardType missing for buy", pending.driverNo());
            }

            Date effect = new Date();
            Date expire = plusDays(effect, pending.cardType());

            DriverVipBuyParam param = DriverVipBuyParam.builder()
                    .driverNo(pending.driverNo())
                    .goodsOrderNo(oid)
                    .cardType(pending.cardType())
                    .effectTime(effect)
                    .expireTime(expire)
                    .minAddIncome(pending.minAddIncome())
                    .maxAddIncome(pending.maxAddIncome())
                    .firstBuyFlag(pending.firstBuyFlag())
                    .originalPrice(pending.originalPriceFen())
                    .sellingPrice(pending.sellingPriceFen())
                    .applyOrderToken(pending.applyOrderToken())
                    .driverVipCardEquityInfoParamList(
                            pending.equities().isEmpty() ? null : pending.equities())
                    .build();

            ResultDTO<DriverVipBuyDTO> result = driverVipApi.buy(param);
            if (result == null) {
                return err("null_result", "buy returned null", pending.driverNo());
            }
            if (!result.isSuccess()) {
                return err("rpc_not_success", "code=" + result.getCode() + " msg=" + result.getMsg(),
                        pending.driverNo());
            }
            DriverVipBuyDTO data = result.getData();
            pendingPays.remove(oid);

            ObjectNode root = objectMapper.createObjectNode();
            root.put("ok", true);
            root.put("orderId", oid);
            root.put("skuId", pending.skuNo());
            root.put("name", pending.name());
            root.put("price", fenToYuan(pending.sellingPriceFen()));
            root.put("sellingPrice", String.valueOf(fenToYuan(pending.sellingPriceFen())));
            root.put("crossedPrice", String.valueOf(fenToYuan(pending.originalPriceFen())));
            root.put("minAddIncome", String.valueOf(pending.minAddIncome()));
            if (pending.cardType() != null) {
                root.put("cardType", pending.cardType());
            }
            if (pending.firstBuyFlag() != null) {
                root.put("firstBuyFlag", pending.firstBuyFlag());
            }
            root.put("expireTime", expire.getTime());
            root.put("status", "paid");
            root.put("source", "dubbo:DriverVipApi#buy");
            root.put("driverNo", pending.driverNo());
            if (data != null && data.getCardNo() != null) {
                root.put("cardNo", data.getCardNo());
            }
            String json = objectMapper.writeValueAsString(root);
            log.info("[Dubbo] ← buy | orderNo={} | cardNo={}",
                    oid, data == null ? null : data.getCardNo());
            return json;
        } catch (Exception e) {
            log.warn("[Dubbo] buy failed | orderNo={} | err={}", oid, e.toString());
            return "{\"ok\":false,\"error\":\"dubbo_exception\",\"message\":\""
                    + e.getClass().getSimpleName() + ": " + (e.getMessage() == null ? "" : e.getMessage())
                    + "\",\"orderId\":\"" + oid + "\"}";
        }
    }

    private ObjectNode activeVipToJson(DriverVipDTO vip) {
        ObjectNode one = objectMapper.createObjectNode();
        one.put("cardNo", nullToEmpty(vip.getCardNo()));
        if (vip.getCardType() != null) {
            one.put("cardType", vip.getCardType());
            one.put("cardTypeLabel", cardTypeLabel(vip.getCardType()));
        }
        if (vip.getExpireTime() != null) {
            one.put("expireTime", vip.getExpireTime().getTime());
        }
        one.put("minAddIncome", nullToEmpty(vip.getMinAddIncome()));
        one.put("maxAddIncome", nullToEmpty(vip.getMaxAddIncome()));
        one.put("totalIncome", nullToEmpty(vip.getTotalIncome()));
        if (vip.getVipTaskDTO() != null) {
            ObjectNode task = one.putObject("task");
            task.put("taskTsh", nullToEmpty(vip.getVipTaskDTO().getTaskTsh()));
            task.put("taskOrderCount", nullToEmpty(vip.getVipTaskDTO().getTaskOrderCount()));
            task.put("currentTsh", nullToEmpty(vip.getVipTaskDTO().getCurrentTsh()));
            task.put("currentOrderCount", nullToEmpty(vip.getVipTaskDTO().getCurrentOrderCount()));
            task.put("taskPrice", nullToEmpty(vip.getVipTaskDTO().getTaskPrice()));
        }
        return one;
    }

    private static String cardTypeLabel(Integer cardType) {
        if (cardType == null) {
            return "";
        }
        VipCardTypeEnum t = VipCardTypeEnum.getByCode(cardType);
        return t == null ? cardType + "天卡" : t.getDesc();
    }

    /**
     * 下单 RPC 失败：把业务码/文案结构化，便于 brain 识别待支付订单等场景。
     */
    private String orderRpcErr(Object code, String msg, long driverNo, String skuId) {
        String message = msg == null ? "" : msg.trim();
        String codeText = code == null ? "" : String.valueOf(code);
        String error = classifyOrderError(codeText, message);
        ObjectNode root = objectMapper.createObjectNode();
        root.put("ok", false);
        root.put("error", error);
        root.put("rpcCode", codeText);
        root.put("message", message);
        root.put("driverNo", driverNo);
        root.put("skuId", skuId == null ? "" : skuId);
        root.put("hint", orderErrorHint(error, message));
        try {
            return objectMapper.writeValueAsString(root);
        } catch (Exception e) {
            return err("rpc_not_success", "code=" + codeText + " msg=" + message, driverNo);
        }
    }

    private static String classifyOrderError(String code, String message) {
        String blob = ((code == null ? "" : code) + " " + (message == null ? "" : message)).toLowerCase();
        // 常见：已有待支付订单 / 未支付订单未关闭
        if (blob.contains("待支付")
                || blob.contains("未支付")
                || blob.contains("未完成订单")
                || blob.contains("存在订单")
                || blob.contains("有未支付")
                || blob.contains("pending")
                || blob.contains("unpaid")) {
            return "pending_unpaid_order";
        }
        if (blob.contains("库存") || blob.contains("售罄") || blob.contains("同步")) {
            return "sku_unavailable";
        }
        if (blob.contains("生效") || blob.contains("已开通") || blob.contains("已购买")) {
            return "already_active_vip";
        }
        return "rpc_not_success";
    }

    private static String orderErrorHint(String error, String message) {
        if ("pending_unpaid_order".equals(error)) {
            return "存在待支付订单，请先完成或取消原订单后再下单；可引导用户去支付页处理，或稍后重试";
        }
        if ("sku_unavailable".equals(error)) {
            return "该 SKU 暂不可售（库存/同步），请引导用户改选其他天数卡或稍后重试";
        }
        if ("already_active_vip".equals(error)) {
            return "司机已有生效中超级版，勿重复下单；请先用 estimateProduct/home 描述当前卡";
        }
        if (message != null && !message.isBlank()) {
            return "下单失败：" + message;
        }
        return "下单失败，请根据 rpcCode/message 转告用户并允许改选 SKU";
    }

    private ObjectNode skuToJson(VipSkuDTO sku) {
        ObjectNode one = objectMapper.createObjectNode();
        one.put("skuId", nullToEmpty(sku.getSkuNo()));
        one.put("spuNo", nullToEmpty(sku.getSpuNo()));
        one.put("spuType", "super");
        one.put("name", buildName(sku));
        one.put("price", parsePriceYuan(sku.getSellingPrice()));
        one.put("sellingPrice", nullToEmpty(sku.getSellingPrice()));
        one.put("crossedPrice", nullToEmpty(sku.getCrossedPrice()));
        one.put("applyOrderToken", nullToEmpty(sku.getApplyOrderToken()));
        one.put("minAddIncome", nullToEmpty(sku.getMinAddIncome()));
        if (sku.getCardType() != null) {
            one.put("cardType", sku.getCardType());
        }
        if (sku.getFirstBuyFlag() != null) {
            one.put("firstBuyFlag", sku.getFirstBuyFlag());
        }
        if (sku.getStockQuantity() != null) {
            one.put("stockQuantity", sku.getStockQuantity());
        }
        one.put("cornerMark", nullToEmpty(sku.getCornerMark()));
        ArrayNode eqs = one.putArray("equities");
        if (sku.getVipEquityDTOS() != null) {
            for (VipEquityDTO e : sku.getVipEquityDTOS()) {
                if (e == null || e.getEquityType() == null) {
                    continue;
                }
                ObjectNode eq = eqs.addObject();
                eq.put("equityType", e.getEquityType());
                if (e.getMaxTimes() != null) {
                    eq.put("maxTimes", e.getMaxTimes());
                }
            }
        }
        return one;
    }

    private static String buildName(VipSkuDTO sku) {
        String typeName = "";
        if (sku.getCardType() != null) {
            VipCardTypeEnum t = VipCardTypeEnum.getByCode(sku.getCardType());
            if (t != null) {
                typeName = t.getDesc();
            }
        }
        String mark = sku.getCornerMark() == null ? "" : sku.getCornerMark().trim();
        if (!typeName.isEmpty() && !mark.isEmpty()) {
            return "超级版·" + typeName + "（" + mark + "）";
        }
        if (!typeName.isEmpty()) {
            return "超级版·" + typeName;
        }
        if (!mark.isEmpty()) {
            return mark;
        }
        if (sku.getSkuNo() != null && !sku.getSkuNo().isBlank()) {
            return "超级版-" + sku.getSkuNo();
        }
        return "超级版商品";
    }

    private static Date plusDays(Date from, int days) {
        Calendar cal = Calendar.getInstance();
        cal.setTime(from);
        cal.add(Calendar.DAY_OF_MONTH, Math.max(days, 1));
        return cal.getTime();
    }

    private static int yuanToFen(String yuan) {
        if (yuan == null || yuan.isBlank()) {
            return 0;
        }
        try {
            return new BigDecimal(yuan.trim())
                    .movePointRight(2)
                    .setScale(0, RoundingMode.HALF_UP)
                    .intValueExact();
        } catch (Exception e) {
            return 0;
        }
    }

    private static double fenToYuan(int fen) {
        return BigDecimal.valueOf(fen).movePointLeft(2).doubleValue();
    }

    private static double parsePriceYuan(String sellingPrice) {
        if (sellingPrice == null || sellingPrice.isBlank()) {
            return 0;
        }
        try {
            return Double.parseDouble(sellingPrice.trim());
        } catch (NumberFormatException e) {
            return 0;
        }
    }

    private static int parseIntOrZero(String s) {
        if (s == null || s.isBlank()) {
            return 0;
        }
        try {
            return new BigDecimal(s.trim()).intValue();
        } catch (Exception e) {
            return 0;
        }
    }

    private static String text(JsonNode node, String... fields) {
        if (node == null) {
            return "";
        }
        for (String f : fields) {
            if (node.has(f) && !node.get(f).isNull()) {
                String v = node.get(f).asText("").trim();
                if (!v.isEmpty()) {
                    return v;
                }
            }
        }
        return "";
    }

    private static String nullToEmpty(String s) {
        return s == null ? "" : s;
    }

    private String err(String code, String message, long driverNo) {
        ObjectNode root = objectMapper.createObjectNode();
        root.put("ok", false);
        root.put("error", code);
        root.put("message", message == null ? "" : message);
        root.put("driverNo", driverNo);
        try {
            return objectMapper.writeValueAsString(root);
        } catch (Exception e) {
            return "{\"ok\":false,\"error\":\"" + code + "\"}";
        }
    }

    private record PendingPay(
            long driverNo,
            String orderNo,
            String applyOrderToken,
            Integer cardType,
            int sellingPriceFen,
            int originalPriceFen,
            int minAddIncome,
            int maxAddIncome,
            Integer firstBuyFlag,
            String name,
            String skuNo,
            List<DriverVipCardEquityInfoParam> equities) {
    }
}
