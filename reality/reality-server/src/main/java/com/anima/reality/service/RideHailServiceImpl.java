package com.anima.reality.service;

import com.anima.reality.api.RideHailService;
import com.anima.reality.api.dto.RideCancelResult;
import com.anima.reality.api.dto.RideEstimateResult;
import com.anima.reality.api.dto.RideOrderResult;
import com.anima.reality.api.dto.RidePoiDTO;
import com.anima.reality.api.dto.RideQueryResult;
import com.anima.reality.api.dto.RideVehicleDTO;
import com.anima.reality.api.dto.SearchPoiResult;
import com.anima.reality.repo.RideRepository;
import com.anima.reality.repo.model.RideEstimateRow;
import com.anima.reality.repo.model.RideOrderRow;
import com.anima.reality.repo.model.RidePoiRow;
import org.apache.dubbo.config.annotation.DubboService;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.transaction.annotation.Transactional;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.time.Duration;
import java.time.LocalDateTime;
import java.time.format.DateTimeFormatter;
import java.util.ArrayList;
import java.util.List;
import java.util.UUID;

/**
 * 乘客打车：搜点、预估、下单、查单、取消。行程状态按创建后经过的秒数推进。
 */
@DubboService(interfaceClass = RideHailService.class)
public class RideHailServiceImpl implements RideHailService {

    private static final Logger log = LoggerFactory.getLogger(RideHailServiceImpl.class);
    private static final DateTimeFormatter TS = DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm:ss");
    private static final BigDecimal CANCEL_FEE = new BigDecimal("5.00");

    private final RideRepository rideRepository;

    public RideHailServiceImpl(RideRepository rideRepository) {
        this.rideRepository = rideRepository;
    }

    @Override
    public SearchPoiResult searchPoi(String keyword) {
        String q = trim(keyword);
        log.info("[reality] → searchPoi | keyword={}", q);
        if (q.isEmpty()) {
            return SearchPoiResult.fail("keyword_required", "keyword required");
        }
        try {
            List<RidePoiDTO> pois = rideRepository.searchPoi(q);
            log.info("[reality] ← searchPoi | keyword={} | n={}", q, pois.size());
            return SearchPoiResult.ok(q, pois);
        } catch (Exception e) {
            log.warn("[reality] searchPoi failed | err={}", e.toString());
            return SearchPoiResult.fail("db_error", e.getClass().getSimpleName() + ": " + e.getMessage());
        }
    }

    @Override
    public RideEstimateResult estimate(long passengerNo, String originPoiId, String destPoiId) {
        log.info("[reality] → rideEstimate | passengerNo={} | origin={} | dest={}",
                passengerNo, originPoiId, destPoiId);
        if (passengerNo <= 0) {
            return RideEstimateResult.fail(passengerNo, "passenger_required", "passengerNo required", null);
        }
        RidePoiRow origin = rideRepository.findPoi(trim(originPoiId)).orElse(null);
        RidePoiRow dest = rideRepository.findPoi(trim(destPoiId)).orElse(null);
        if (origin == null || dest == null) {
            return RideEstimateResult.fail(passengerNo, "poi_not_found", "origin or dest poi not found",
                    "search poi first and pass returned poiId");
        }
        if (origin.getPoiId().equals(dest.getPoiId())) {
            return RideEstimateResult.fail(passengerNo, "same_poi", "origin and dest are the same",
                    "choose a different destination");
        }
        try {
            List<RideVehicleDTO> vehicles = buildVehicles(origin, dest);
            String token = "est-" + UUID.randomUUID().toString().replace("-", "").substring(0, 16);
            LocalDateTime expire = LocalDateTime.now().plusMinutes(10);
            RideEstimateRow row = new RideEstimateRow();
            row.setEstimateToken(token);
            row.setPassengerNo(passengerNo);
            row.setOriginPoiId(origin.getPoiId());
            row.setDestPoiId(dest.getPoiId());
            row.setOriginName(origin.getName());
            row.setDestName(dest.getName());
            row.setVehiclesJson(rideRepository.toJson(vehicles));
            row.setExpireAt(expire);
            rideRepository.insertEstimate(row);

            RideEstimateResult result = new RideEstimateResult();
            result.setOk(true);
            result.setPassengerNo(passengerNo);
            result.setEstimateToken(token);
            result.setOriginPoiId(origin.getPoiId());
            result.setDestPoiId(dest.getPoiId());
            result.setOriginName(origin.getName());
            result.setDestName(dest.getName());
            result.setExpireAt(expire.format(TS));
            result.setVehicles(vehicles);
            log.info("[reality] ← rideEstimate | token={} | vehicles={}", token, vehicles.size());
            return result;
        } catch (Exception e) {
            log.warn("[reality] rideEstimate failed | err={}", e.toString());
            return RideEstimateResult.fail(passengerNo, "db_error",
                    e.getClass().getSimpleName() + ": " + e.getMessage(), null);
        }
    }

    @Override
    @Transactional
    public RideOrderResult createOrder(long passengerNo, String estimateToken, String vehicleType) {
        log.info("[reality] → rideCreate | passengerNo={} | token={} | vehicle={}",
                passengerNo, estimateToken, vehicleType);
        if (passengerNo <= 0) {
            return RideOrderResult.fail(passengerNo, "passenger_required", "passengerNo required", null);
        }
        RideOrderRow active = refresh(rideRepository.findActive(passengerNo).orElse(null));
        if (active != null && isOpen(active.getStatus())) {
            return RideOrderResult.fail(passengerNo, "active_order",
                    "passenger already has an open ride " + active.getOrderId(),
                    "query or cancel the current order first");
        }
        RideEstimateRow estimate = rideRepository.findEstimate(trim(estimateToken)).orElse(null);
        if (estimate == null) {
            return RideOrderResult.fail(passengerNo, "estimate_not_found", "estimate token not found",
                    "re-run estimate");
        }
        if (estimate.getPassengerNo() == null || estimate.getPassengerNo() != passengerNo) {
            return RideOrderResult.fail(passengerNo, "estimate_owner_mismatch",
                    "estimate token does not belong to this passenger", "re-run estimate");
        }
        if (estimate.getExpireAt() != null && estimate.getExpireAt().isBefore(LocalDateTime.now())) {
            return RideOrderResult.fail(passengerNo, "estimate_expired", "estimate token expired",
                    "re-run estimate");
        }
        RideVehicleDTO vehicle = matchVehicle(rideRepository.parseVehicles(estimate.getVehiclesJson()), vehicleType);
        if (vehicle == null) {
            return RideOrderResult.fail(passengerNo, "vehicle_not_matched",
                    "vehicleType not in this estimate", "use a vehicleType returned by estimate");
        }
        try {
            String orderId = "RIDE-" + UUID.randomUUID().toString().replace("-", "").substring(0, 12);
            RideOrderRow row = new RideOrderRow();
            row.setOrderId(orderId);
            row.setPassengerNo(passengerNo);
            row.setEstimateToken(estimate.getEstimateToken());
            row.setOriginName(estimate.getOriginName());
            row.setDestName(estimate.getDestName());
            row.setVehicleType(vehicle.getVehicleType());
            row.setVehicleName(vehicle.getName());
            row.setPrice(new BigDecimal(vehicle.getPrice()));
            rideRepository.insertOrder(row);

            RideOrderResult result = new RideOrderResult();
            result.setOk(true);
            result.setPassengerNo(passengerNo);
            result.setOrderId(orderId);
            result.setStatus("matching");
            result.setOriginName(estimate.getOriginName());
            result.setDestName(estimate.getDestName());
            result.setVehicleType(vehicle.getVehicleType());
            result.setVehicleName(vehicle.getName());
            result.setPrice(vehicle.getPrice());
            log.info("[reality] ← rideCreate | orderId={}", orderId);
            return result;
        } catch (Exception e) {
            log.warn("[reality] rideCreate failed | err={}", e.toString());
            return RideOrderResult.fail(passengerNo, "db_error",
                    e.getClass().getSimpleName() + ": " + e.getMessage(), null);
        }
    }

    @Override
    public RideQueryResult queryOrder(long passengerNo, String orderId) {
        log.info("[reality] → rideQuery | passengerNo={} | orderId={}", passengerNo, orderId);
        RideOrderRow row = rideRepository.findOrder(trim(orderId)).orElse(null);
        if (row == null) {
            return RideQueryResult.fail(passengerNo, "order_not_found", "order not found");
        }
        if (row.getPassengerNo() == null || row.getPassengerNo() != passengerNo) {
            return RideQueryResult.fail(passengerNo, "order_owner_mismatch", "order does not belong to this passenger");
        }
        return toQuery(refresh(row));
    }

    @Override
    public RideQueryResult findActiveOrder(long passengerNo) {
        RideOrderRow row = refresh(rideRepository.findActive(passengerNo).orElse(null));
        if (row == null || !isOpen(row.getStatus())) {
            RideQueryResult empty = new RideQueryResult();
            empty.setOk(true);
            empty.setPassengerNo(passengerNo);
            empty.setStatus("none");
            empty.setStatusText("当前没有进行中的行程");
            return empty;
        }
        return toQuery(row);
    }

    @Override
    @Transactional
    public RideCancelResult cancelOrder(long passengerNo, String orderId, boolean confirm) {
        log.info("[reality] → rideCancel | passengerNo={} | orderId={} | confirm={}",
                passengerNo, orderId, confirm);
        RideOrderRow row = refresh(rideRepository.findOrder(trim(orderId)).orElse(null));
        if (row == null) {
            return RideCancelResult.fail(passengerNo, orderId, "order_not_found", "order not found", null);
        }
        if (row.getPassengerNo() == null || row.getPassengerNo() != passengerNo) {
            return RideCancelResult.fail(passengerNo, orderId, "order_owner_mismatch",
                    "order does not belong to this passenger", null);
        }
        String status = row.getStatus();
        if ("cancelled".equals(status)) {
            RideCancelResult done = new RideCancelResult();
            done.setOk(true);
            done.setPassengerNo(passengerNo);
            done.setOrderId(row.getOrderId());
            done.setStatus("cancelled");
            done.setCancelFee(money(row.getCancelFee()));
            return done;
        }
        if ("in_trip".equals(status) || "completed".equals(status)) {
            return RideCancelResult.fail(passengerNo, orderId, "cannot_cancel",
                    "trip already started or finished", "cannot cancel after trip starts");
        }
        boolean feeNeeded = "accepted".equals(status) || "arrived".equals(status);
        if (feeNeeded && !confirm) {
            RideCancelResult wait = new RideCancelResult();
            wait.setOk(true);
            wait.setPassengerNo(passengerNo);
            wait.setOrderId(row.getOrderId());
            wait.setStatus(status);
            wait.setRequiresConfirmation(true);
            wait.setCancelFee(CANCEL_FEE.toPlainString());
            wait.setHint("司机已接单，取消将收取 5.00 元，请确认后再取消");
            return wait;
        }
        BigDecimal fee = feeNeeded ? CANCEL_FEE : BigDecimal.ZERO;
        int n = rideRepository.markCancelled(row.getOrderId(), fee);
        if (n <= 0) {
            return RideCancelResult.fail(passengerNo, orderId, "cancel_failed", "order status changed",
                    "query order and retry");
        }
        RideCancelResult result = new RideCancelResult();
        result.setOk(true);
        result.setPassengerNo(passengerNo);
        result.setOrderId(row.getOrderId());
        result.setStatus("cancelled");
        result.setCancelFee(fee.toPlainString());
        log.info("[reality] ← rideCancel | orderId={} | fee={}", orderId, fee);
        return result;
    }

    private RideOrderRow refresh(RideOrderRow row) {
        if (row == null || row.getCreatedAt() == null) {
            return row;
        }
        if ("cancelled".equals(row.getStatus()) || "completed".equals(row.getStatus())) {
            return row;
        }
        long seconds = Math.max(0, Duration.between(row.getCreatedAt(), LocalDateTime.now()).getSeconds());
        String next;
        String driver = null;
        String phone = null;
        String plate = null;
        if (seconds < 12) {
            next = "matching";
        } else if (seconds < 24) {
            next = "accepted";
            driver = "王师傅";
            phone = "13800001111";
            plate = "京A·D1024";
        } else if (seconds < 40) {
            next = "arrived";
            driver = "王师傅";
            phone = "13800001111";
            plate = "京A·D1024";
        } else if (seconds < 80) {
            next = "in_trip";
            driver = "王师傅";
            phone = "13800001111";
            plate = "京A·D1024";
        } else {
            next = "completed";
            driver = "王师傅";
            phone = "13800001111";
            plate = "京A·D1024";
        }
        if (!next.equals(row.getStatus())
                || (driver != null && (row.getDriverName() == null || row.getDriverName().isBlank()))) {
            rideRepository.updateProgress(row.getOrderId(), next, driver, phone, plate);
            row.setStatus(next);
            row.setDriverName(driver);
            row.setDriverPhone(phone);
            row.setCarPlate(plate);
        }
        return row;
    }

    private RideQueryResult toQuery(RideOrderRow row) {
        RideQueryResult result = new RideQueryResult();
        result.setOk(true);
        result.setPassengerNo(row.getPassengerNo() == null ? 0 : row.getPassengerNo());
        result.setOrderId(row.getOrderId());
        result.setStatus(row.getStatus());
        result.setStatusText(statusText(row.getStatus()));
        result.setOriginName(row.getOriginName());
        result.setDestName(row.getDestName());
        result.setVehicleName(row.getVehicleName());
        result.setPrice(money(row.getPrice()));
        result.setDriverName(row.getDriverName());
        result.setDriverPhone(row.getDriverPhone());
        result.setCarPlate(row.getCarPlate());
        result.setEtaMinutes(etaOf(row.getStatus()));
        return result;
    }

    private List<RideVehicleDTO> buildVehicles(RidePoiRow origin, RidePoiRow dest) {
        int span = Math.abs(nz(origin.getSeqNo()) - nz(dest.getSeqNo()));
        BigDecimal km = BigDecimal.valueOf(3 + span * 2.4).setScale(1, RoundingMode.HALF_UP);
        List<RideVehicleDTO> list = new ArrayList<>();
        list.add(vehicle("express", "快车", km, new BigDecimal("1.80"), 4));
        list.add(vehicle("premier", "专车", km, new BigDecimal("2.60"), 6));
        list.add(vehicle("discount", "特惠", km, new BigDecimal("1.40"), 5));
        return list;
    }

    private static RideVehicleDTO vehicle(String type, String name, BigDecimal km, BigDecimal unit, int eta) {
        BigDecimal price = km.multiply(unit).add(new BigDecimal("8.00")).setScale(2, RoundingMode.HALF_UP);
        RideVehicleDTO dto = new RideVehicleDTO();
        dto.setVehicleType(type);
        dto.setName(name);
        dto.setPrice(price.toPlainString());
        dto.setEtaMinutes(eta);
        return dto;
    }

    private static RideVehicleDTO matchVehicle(List<RideVehicleDTO> vehicles, String vehicleType) {
        String want = trim(vehicleType);
        if (want.isEmpty() || vehicles == null) {
            return null;
        }
        for (RideVehicleDTO item : vehicles) {
            if (want.equals(item.getVehicleType()) || want.equals(item.getName())) {
                return item;
            }
        }
        return null;
    }

    private static boolean isOpen(String status) {
        return "matching".equals(status) || "accepted".equals(status)
                || "arrived".equals(status) || "in_trip".equals(status);
    }

    private static String statusText(String status) {
        return switch (status == null ? "" : status) {
            case "matching" -> "正在为您匹配司机";
            case "accepted" -> "司机已接单，正在赶来";
            case "arrived" -> "司机已到达上车点";
            case "in_trip" -> "行程进行中";
            case "completed" -> "行程已结束";
            case "cancelled" -> "订单已取消";
            default -> status;
        };
    }

    private static Integer etaOf(String status) {
        return switch (status == null ? "" : status) {
            case "matching" -> 6;
            case "accepted" -> 4;
            case "arrived" -> 0;
            case "in_trip" -> 12;
            default -> null;
        };
    }

    private static String money(BigDecimal value) {
        return value == null ? "0.00" : value.setScale(2, RoundingMode.HALF_UP).toPlainString();
    }

    private static int nz(Integer value) {
        return value == null ? 0 : value;
    }

    private static String trim(String value) {
        return value == null ? "" : value.trim();
    }
}
