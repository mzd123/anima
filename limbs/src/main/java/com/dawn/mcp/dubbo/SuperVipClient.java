package com.dawn.mcp.dubbo;

/**
 * 超级版：预估 / 下单 / 支付（Dubbo {@code DriverVipApi}）。
 */
public interface SuperVipClient {

    /** {@code DriverVipApi#driverVipHome} */
    String estimate(long driverNo);

    /**
     * {@code DriverVipApi#applyOrderByCredit}。
     * <p>
     * {@code skuJson} 为预估返回的单个 SKU 对象 JSON（含 applyOrderToken/spuNo/cardType/价格等），
     * 成功后在进程内缓存，供 {@link #confirmPay} 组装 {@code buy} 入参。
     */
    String createOrder(long driverNo, String skuJson);

    /** {@code DriverVipApi#buy}；{@code orderNo} 为下单返回的 goodsOrderNo */
    String confirmPay(String orderNo);
}
