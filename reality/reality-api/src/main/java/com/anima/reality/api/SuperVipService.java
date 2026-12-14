package com.anima.reality.api;

import com.anima.reality.api.dto.ConfirmPayResult;
import com.anima.reality.api.dto.CreateOrderRequest;
import com.anima.reality.api.dto.CreateOrderResult;
import com.anima.reality.api.dto.EstimateResult;

/**
 * 超级版售卖 Dubbo 契约（reality-server 提供，limbs MCP 消费）。
 * <p>
 * 对应 MCP：estimateProduct / createProductOrder / confirmProductPay。
 */
public interface SuperVipService {

    EstimateResult estimate(long driverNo);

    CreateOrderResult createOrder(long driverNo, CreateOrderRequest request);

    ConfirmPayResult confirmPay(String orderNo);
}
