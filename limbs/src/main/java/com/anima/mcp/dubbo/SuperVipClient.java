package com.anima.mcp.dubbo;

/**
 * 超级版：预估 / 下单 / 支付。默认经 Dubbo 调 reality；关闭 Dubbo 时走 {@link MockSuperVipClient}。
 */
public interface SuperVipClient {

    String estimate(long driverNo);

    /** {@code skuJson} 为预估返回的单个 SKU 对象 JSON。 */
    String createOrder(long driverNo, String skuJson);

    String confirmPay(String orderNo);
}