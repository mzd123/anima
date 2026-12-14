package com.anima.reality.service;

import com.anima.reality.api.SuperVipService;
import com.anima.reality.api.dto.ConfirmPayResult;
import com.anima.reality.api.dto.CreateOrderRequest;
import com.anima.reality.api.dto.CreateOrderResult;
import com.anima.reality.api.dto.EstimateResult;
import com.anima.reality.api.dto.VipActiveDTO;
import com.anima.reality.api.dto.VipSkuDTO;
import com.anima.reality.repo.VipRepository;
import com.anima.reality.repo.model.VipOrderRow;
import org.apache.dubbo.config.annotation.DubboService;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.transaction.annotation.Transactional;

import java.math.BigDecimal;
import java.time.LocalDateTime;
import java.util.List;
import java.util.UUID;

/**
 * 超级版预估 / 下单 / 支付（读 MySQL，经 Dubbo 暴露给 limbs）。
 */
@DubboService(interfaceClass = SuperVipService.class)
public class SuperVipServiceImpl implements SuperVipService {

    private static final Logger log = LoggerFactory.getLogger(SuperVipServiceImpl.class);

    private final VipRepository vipRepository;

    public SuperVipServiceImpl(VipRepository vipRepository) {
        this.vipRepository = vipRepository;
    }

    @Override
    public EstimateResult estimate(long driverNo) {
        log.info("[reality] → estimate | driverNo={}", driverNo);
        try {
            VipActiveDTO active = vipRepository.findActiveVip(driverNo).orElse(null);
            List<VipSkuDTO> skus = vipRepository.listOnSaleSkus();
            EstimateResult result = EstimateResult.ok(driverNo, active != null, active, skus);
            log.info("[reality] ← estimate | driverNo={} | hasActive={} | skuCount={}",
                    driverNo, active != null, skus.size());
            return result;
        } catch (Exception e) {
            log.warn("[reality] estimate failed | driverNo={} | err={}", driverNo, e.toString());
            return EstimateResult.fail(driverNo, "db_error", e.getClass().getSimpleName() + ": " + e.getMessage());
        }
    }

    @Override
    @Transactional
    public CreateOrderResult createOrder(long driverNo, CreateOrderRequest request) {
        log.info("[reality] → createOrder | driverNo={}", driverNo);
        if (request == null) {
            return CreateOrderResult.fail(driverNo, "bad_sku", "request required",
                    "pass sku fields from estimateProduct.skus item");
        }
        String skuId = trim(request.getSkuId());
        String spuNo = trim(request.getSpuNo());
        String token = trim(request.getApplyOrderToken());
        if (skuId.isEmpty() || spuNo.isEmpty() || token.isEmpty()) {
            return CreateOrderResult.fail(driverNo, "bad_sku", "skuId/spuNo/applyOrderToken required",
                    "pass skuJson from estimateProduct.skus item");
        }
        try {
            VipSkuDTO sku = vipRepository.findSkuById(skuId).orElse(null);
            if (sku == null) {
                return CreateOrderResult.fail(driverNo, "sku_not_found", "sku not on sale: " + skuId, null);
            }
            if (!spuNo.equals(sku.getSpuNo()) || !token.equals(sku.getApplyOrderToken())) {
                return CreateOrderResult.fail(driverNo, "sku_token_mismatch",
                        "spuNo/applyOrderToken does not match catalog",
                        "re-run estimateProduct and use returned sku");
            }
            if (sku.getStockQuantity() != null && sku.getStockQuantity() <= 0) {
                return CreateOrderResult.fail(driverNo, "out_of_stock", "sku out of stock", null);
            }

            String orderId = "REALITY-ORD-" + UUID.randomUUID().toString().replace("-", "").substring(0, 12);
            BigDecimal price = parsePrice(request.getSellingPrice(), request.getPrice(), sku.getSellingPrice());
            vipRepository.insertOrder(orderId, driverNo, sku, price);
            CreateOrderResult result = CreateOrderResult.ok(
                    orderId, driverNo, sku.getSkuId(), sku.getSpuNo(), sku.getName(), VipSkuDTO.money(price));
            log.info("[reality] ← createOrder | orderId={} | skuId={}", orderId, skuId);
            return result;
        } catch (Exception e) {
            log.warn("[reality] createOrder failed | driverNo={} | err={}", driverNo, e.toString());
            return CreateOrderResult.fail(driverNo, "db_error",
                    e.getClass().getSimpleName() + ": " + e.getMessage(), null);
        }
    }

    @Override
    @Transactional
    public ConfirmPayResult confirmPay(String orderNo) {
        String oid = orderNo == null ? "" : orderNo.trim();
        log.info("[reality] → confirmPay | orderNo={}", oid);
        if (oid.isEmpty()) {
            return ConfirmPayResult.fail("", "order_id_required", "orderId required", null);
        }
        try {
            VipOrderRow order = vipRepository.findOrder(oid).orElse(null);
            if (order == null) {
                return ConfirmPayResult.fail(oid, "order_not_found", "order not found",
                        "orderId must come from createOrder");
            }
            if ("paid".equalsIgnoreCase(order.getStatus())) {
                return ConfirmPayResult.ok(order.getOrderId(), order.getDriverNo(), order.getSkuId(),
                        order.getName(), VipSkuDTO.money(order.getPrice()), order.getCardNo());
            }
            if (!"created".equalsIgnoreCase(order.getStatus())) {
                return ConfirmPayResult.fail(oid, "invalid_status", "order status=" + order.getStatus(), null);
            }

            String cardNo = "REALITY-CARD-" + oid.substring(Math.max(0, oid.length() - 8));
            int updated = vipRepository.markPaid(oid, cardNo);
            if (updated != 1) {
                return ConfirmPayResult.fail(oid, "pay_race", "order already processed", null);
            }

            int cardType = order.getCardType() == null ? 0 : order.getCardType();
            LocalDateTime expire = LocalDateTime.now().plusDays(Math.max(cardType, 1));
            BigDecimal minAdd = null;
            VipSkuDTO sku = vipRepository.findSkuById(order.getSkuId()).orElse(null);
            if (sku != null && sku.getMinAddIncome() != null && !sku.getMinAddIncome().isBlank()) {
                minAdd = new BigDecimal(sku.getMinAddIncome());
            }
            vipRepository.upsertActiveVip(order.getDriverNo(), cardType, cardNo, oid, expire, minAdd);

            ConfirmPayResult result = ConfirmPayResult.ok(
                    order.getOrderId(), order.getDriverNo(), order.getSkuId(),
                    order.getName(), VipSkuDTO.money(order.getPrice()), cardNo);
            log.info("[reality] ← confirmPay | orderId={} | ok", oid);
            return result;
        } catch (Exception e) {
            log.warn("[reality] confirmPay failed | orderNo={} | err={}", oid, e.toString());
            return ConfirmPayResult.fail(oid, "db_error",
                    e.getClass().getSimpleName() + ": " + e.getMessage(), null);
        }
    }

    private static String trim(String v) {
        return v == null ? "" : v.trim();
    }

    private static BigDecimal parsePrice(String sellingPrice, String price, String fallback) {
        for (String candidate : new String[]{sellingPrice, price, fallback}) {
            if (candidate == null || candidate.isBlank()) {
                continue;
            }
            try {
                return new BigDecimal(candidate.trim());
            } catch (NumberFormatException ignored) {
                // try next
            }
        }
        return BigDecimal.ZERO;
    }
}
