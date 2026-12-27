package com.anima.reality.api;

import com.anima.reality.api.dto.RideCancelResult;
import com.anima.reality.api.dto.RideEstimateResult;
import com.anima.reality.api.dto.RideOrderResult;
import com.anima.reality.api.dto.RideQueryResult;
import com.anima.reality.api.dto.SearchPoiResult;

/**
 * 乘客打车 Dubbo 契约。行程状态由 reality 按订单创建时间推进。
 */
public interface RideHailService {

    SearchPoiResult searchPoi(String keyword);

    RideEstimateResult estimate(long passengerNo, String originPoiId, String destPoiId);

    RideOrderResult createOrder(long passengerNo, String estimateToken, String vehicleType);

    RideQueryResult queryOrder(long passengerNo, String orderId);

    RideQueryResult findActiveOrder(long passengerNo);

    RideCancelResult cancelOrder(long passengerNo, String orderId, boolean confirm);
}
