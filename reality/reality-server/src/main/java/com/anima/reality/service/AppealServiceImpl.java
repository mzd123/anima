package com.anima.reality.service;

import com.anima.reality.api.AppealService;
import com.anima.reality.api.dto.AsyncTaskResult;
import com.anima.reality.api.dto.SubmitAppealResult;
import com.anima.reality.repo.AppealRepository;
import com.anima.reality.repo.model.AsyncTaskRow;
import com.anima.reality.repo.model.DriverTripRow;
import com.anima.reality.repo.model.TripAppealRow;
import com.fasterxml.jackson.databind.ObjectMapper;
import jakarta.annotation.PostConstruct;
import jakarta.annotation.PreDestroy;
import org.apache.dubbo.config.annotation.DubboService;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.transaction.support.TransactionSynchronization;
import org.springframework.transaction.support.TransactionSynchronizationManager;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.HexFormat;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;

/**
 * 司机发起行程判责申诉：立刻落库返回句柄，后台 sleep 模拟平台自动审核。
 */
@DubboService(interfaceClass = AppealService.class)
public class AppealServiceImpl implements AppealService {

    private static final Logger log = LoggerFactory.getLogger(AppealServiceImpl.class);

    private final AppealRepository appealRepository;
    private final ObjectMapper objectMapper;
    private final long reviewSleepMs;
    private final ExecutorService executor = Executors.newFixedThreadPool(4, r -> {
        Thread t = new Thread(r, "appeal-review");
        t.setDaemon(true);
        return t;
    });
    private final ConcurrentHashMap<String, Boolean> running = new ConcurrentHashMap<>();

    public AppealServiceImpl(AppealRepository appealRepository,
                             ObjectMapper objectMapper,
                             @Value("${reality.appeal.review-sleep-ms:25000}") long reviewSleepMs) {
        this.appealRepository = appealRepository;
        this.objectMapper = objectMapper;
        this.reviewSleepMs = Math.max(1000L, reviewSleepMs);
    }

    @PostConstruct
    public void recoverOpenTasks() {
        for (AsyncTaskRow task : appealRepository.listOpenTasks()) {
            log.info("[reality] recover appeal task | taskId={} | status={}", task.getTaskId(), task.getStatus());
            enqueueReview(task.getTaskId());
        }
    }

    @PreDestroy
    public void shutdown() {
        executor.shutdownNow();
        try {
            executor.awaitTermination(3, TimeUnit.SECONDS);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
        }
    }

    @Override
    @Transactional
    public SubmitAppealResult submitTripAppeal(long driverNo, String userid, String tripId, String reason) {
        log.info("[reality] → submitTripAppeal | driverNo={} | tripId={} | userid={}", driverNo, tripId, userid);
        if (driverNo <= 0) {
            return SubmitAppealResult.fail(driverNo, "driver_no_required", "缺少司机编号", "服务端应注入司机号");
        }
        String uid = userid == null || userid.isBlank() ? "unknown" : userid.trim();
        String why = (reason == null || reason.isBlank()) ? "司机对扣罚不服，申请平台复核" : reason.trim();

        TripAppealRow open = appealRepository.findOpenAppeal(driverNo).orElse(null);
        if (open != null && open.getTaskId() != null) {
            enqueueReviewAfterCommit(open.getTaskId());
            SubmitAppealResult reused = SubmitAppealResult.accepted(
                    open.getTaskId(), open.getApplyId(), open.getTripId(), driverNo, true);
            log.info("[reality] ← submitTripAppeal reuse | taskId={}", open.getTaskId());
            return reused;
        }

        DriverTripRow trip = resolveTrip(driverNo, tripId);
        if (trip == null) {
            return SubmitAppealResult.fail(driverNo, "no_appealable_trip",
                    "当前没有可申诉的扣罚行程", "请确认最近行程是否被扣违约金或取消费");
        }
        if (!driverOwns(trip, driverNo)) {
            return SubmitAppealResult.fail(driverNo, "trip_not_owned", "行程不属于当前司机", "请核对行程");
        }
        if (trip.getPenaltyAmount() == null || trip.getPenaltyAmount().compareTo(BigDecimal.ZERO) <= 0) {
            return SubmitAppealResult.fail(driverNo, "no_penalty", "该行程没有可申诉的扣罚", "无需申诉");
        }

        TripAppealRow existed = appealRepository.findAppealByTrip(trip.getTripId()).orElse(null);
        if (existed != null) {
            if (isOpenAppeal(existed.getStatus()) && existed.getTaskId() != null) {
                enqueueReviewAfterCommit(existed.getTaskId());
                return SubmitAppealResult.accepted(
                        existed.getTaskId(), existed.getApplyId(), existed.getTripId(), driverNo, true);
            }
            return SubmitAppealResult.fail(driverNo, "already_appealed",
                    "该行程已经申诉过", "同一行程演示环境只受理一次申诉");
        }
        if (!"completed".equals(trip.getStatus()) && !"appealing".equals(trip.getStatus())) {
            return SubmitAppealResult.fail(driverNo, "trip_not_appealable",
                    "该行程当前不可申诉", "仅已完成且带扣罚的行程可发起申诉");
        }

        String applyId = "APL-" + UUID.randomUUID().toString().replace("-", "").substring(0, 16);
        String taskId = "TASK-" + UUID.randomUUID().toString().replace("-", "").substring(0, 16);
        String idem = idempotencyKey(driverNo, trip.getTripId());

        AsyncTaskRow byIdem = appealRepository.findTaskByIdempotency(idem).orElse(null);
        if (byIdem != null && isOpenTask(byIdem.getStatus())) {
            enqueueReviewAfterCommit(byIdem.getTaskId());
            return SubmitAppealResult.accepted(byIdem.getTaskId(), byIdem.getBizId(), trip.getTripId(), driverNo, true);
        }

        int marked = appealRepository.markTripStatus(trip.getTripId(), "completed", "appealing");
        if (marked <= 0 && !"appealing".equals(trip.getStatus())) {
            return SubmitAppealResult.fail(driverNo, "trip_busy", "行程状态已变化，请稍后重试", "请重新发起申诉");
        }

        appealRepository.insertAppeal(applyId, trip.getTripId(), driverNo, uid, why, taskId);
        appealRepository.insertTask(taskId, applyId, driverNo, uid, idem);
        appealRepository.insertEvent(taskId, applyId, null, "submitted", "申诉已受理");

        enqueueReviewAfterCommit(taskId);
        SubmitAppealResult ok = SubmitAppealResult.accepted(taskId, applyId, trip.getTripId(), driverNo, false);
        log.info("[reality] ← submitTripAppeal accepted | taskId={} | applyId={} | tripId={}",
                taskId, applyId, trip.getTripId());
        return ok;
    }

    @Override
    public AsyncTaskResult getTask(String taskId) {
        if (taskId == null || taskId.isBlank()) {
            return AsyncTaskResult.missing("");
        }
        AsyncTaskRow task = appealRepository.findTask(taskId.trim()).orElse(null);
        if (task == null) {
            return AsyncTaskResult.missing(taskId);
        }
        TripAppealRow appeal = appealRepository.findAppeal(task.getBizId()).orElse(null);
        DriverTripRow trip = appeal == null ? null : appealRepository.findTrip(appeal.getTripId()).orElse(null);

        AsyncTaskResult r = new AsyncTaskResult();
        r.setOk(true);
        r.setTaskId(task.getTaskId());
        r.setTaskType(task.getTaskType());
        r.setApplyId(task.getBizId());
        r.setStatus(task.getStatus());
        r.setProgress(task.getProgress());
        r.setDriverNo(task.getDriverNo());
        r.setFailReason(task.getError());
        if (appeal != null) {
            r.setTripId(appeal.getTripId());
            r.setResultAmount(money(appeal.getResultAmount()));
            r.setResultMessage(appeal.getResultMessage());
            if (appeal.getFailReason() != null) {
                r.setFailReason(appeal.getFailReason());
            }
            r.setMessage(progressMessage(task.getProgress(), appeal));
        } else {
            r.setMessage(progressMessage(task.getProgress(), null));
        }
        if (trip != null) {
            r.setPenaltyAmount(money(trip.getPenaltyAmount()));
            r.setPenaltyReason(trip.getPenaltyReason());
            r.setStartAddr(trip.getStartAddr());
            r.setEndAddr(trip.getEndAddr());
        }
        return r;
    }

    /** 提交事务未提交时审核线程可能查不到任务；提交后再入队。 */
    private void enqueueReviewAfterCommit(String taskId) {
        if (TransactionSynchronizationManager.isSynchronizationActive()) {
            TransactionSynchronizationManager.registerSynchronization(new TransactionSynchronization() {
                @Override
                public void afterCommit() {
                    enqueueReview(taskId);
                }
            });
            return;
        }
        enqueueReview(taskId);
    }

    private void enqueueReview(String taskId) {
        if (taskId == null || taskId.isBlank()) {
            return;
        }
        if (running.putIfAbsent(taskId, Boolean.TRUE) != null) {
            return;
        }
        executor.submit(() -> {
            try {
                runReview(taskId);
            } catch (Exception e) {
                log.warn("[reality] appeal review failed | taskId={} | err={}", taskId, e.toString());
                failTask(taskId, "review_error", e.getMessage() == null ? "审核失败" : e.getMessage());
            } finally {
                running.remove(taskId);
            }
        });
    }

    private void runReview(String taskId) throws InterruptedException {
        AsyncTaskRow task = appealRepository.findTask(taskId).orElse(null);
        if (task == null || !isOpenTask(task.getStatus())) {
            return;
        }
        TripAppealRow appeal = appealRepository.findAppeal(task.getBizId()).orElse(null);
        if (appeal == null) {
            failTask(taskId, "appeal_missing", "申诉单不存在");
            return;
        }

        String from = appeal.getStatus();
        appealRepository.markTaskWorking(taskId);
        appealRepository.markAppealReviewing(appeal.getApplyId());
        if (!"reviewing".equals(from)) {
            appealRepository.insertEvent(taskId, appeal.getApplyId(), from, "reviewing", "平台自动审核中");
        }

        long sleepMs = remainingSleepMs(task);
        log.info("[reality] appeal reviewing | taskId={} | sleepMs={}", taskId, sleepMs);
        Thread.sleep(sleepMs);

        AsyncTaskRow latest = appealRepository.findTask(taskId).orElse(null);
        if (latest == null || !isOpenTask(latest.getStatus())) {
            return;
        }
        DriverTripRow trip = appealRepository.findTrip(appeal.getTripId()).orElse(null);
        BigDecimal amount = trip == null || trip.getPenaltyAmount() == null
                ? BigDecimal.ZERO : trip.getPenaltyAmount();
        String message = "申诉通过，扣罚 " + money(amount) + " 元已补回";

        Map<String, Object> result = new LinkedHashMap<>();
        result.put("tripId", appeal.getTripId());
        result.put("applyId", appeal.getApplyId());
        result.put("approved", true);
        result.put("resultAmount", money(amount));
        result.put("resultMessage", message);
        String json;
        try {
            json = objectMapper.writeValueAsString(result);
        } catch (Exception e) {
            json = "{\"approved\":true}";
        }

        appealRepository.markAppealApproved(appeal.getApplyId(), amount, message);
        appealRepository.markTripStatus(appeal.getTripId(), "appealing", "penalty_reversed");
        appealRepository.markTaskCompleted(taskId, "approved", json);
        appealRepository.insertEvent(taskId, appeal.getApplyId(), "reviewing", "approved", message);
        log.info("[reality] appeal approved | taskId={} | applyId={}", taskId, appeal.getApplyId());
    }

    private void failTask(String taskId, String error, String message) {
        AsyncTaskRow task = appealRepository.findTask(taskId).orElse(null);
        if (task == null) {
            return;
        }
        TripAppealRow appeal = appealRepository.findAppeal(task.getBizId()).orElse(null);
        appealRepository.markTaskFailed(taskId, message);
        if (appeal != null) {
            appealRepository.markAppealFailed(appeal.getApplyId(), message);
            appealRepository.markTripStatus(appeal.getTripId(), "appealing", "completed");
            appealRepository.insertEvent(taskId, appeal.getApplyId(), appeal.getStatus(), "failed", message);
        }
        log.warn("[reality] appeal failed | taskId={} | error={} | message={}", taskId, error, message);
    }

    private DriverTripRow resolveTrip(long driverNo, String tripId) {
        if (tripId != null && !tripId.isBlank()) {
            return appealRepository.findTrip(tripId.trim()).orElse(null);
        }
        DriverTripRow appealing = appealRepository.findAppealingTrip(driverNo).orElse(null);
        if (appealing != null) {
            return appealing;
        }
        return appealRepository.findLatestAppealable(driverNo).orElse(null);
    }

    private long remainingSleepMs(AsyncTaskRow task) {
        if (task.getStartedAt() == null) {
            return reviewSleepMs;
        }
        long elapsed = java.time.Duration.between(task.getStartedAt(), java.time.LocalDateTime.now()).toMillis();
        long left = reviewSleepMs - Math.max(0L, elapsed);
        return Math.max(1000L, left);
    }

    private static boolean driverOwns(DriverTripRow trip, long driverNo) {
        return trip.getDriverNo() == driverNo;
    }

    private static boolean isOpenAppeal(String status) {
        return "submitted".equals(status) || "reviewing".equals(status);
    }

    private static boolean isOpenTask(String status) {
        return "accepted".equals(status) || "working".equals(status);
    }

    private static String progressMessage(String progress, TripAppealRow appeal) {
        if ("approved".equals(progress) && appeal != null && appeal.getResultMessage() != null) {
            return appeal.getResultMessage();
        }
        if ("rejected".equals(progress) && appeal != null && appeal.getResultMessage() != null) {
            return appeal.getResultMessage();
        }
        if ("reviewing".equals(progress) || "working".equals(progress)) {
            return "平台自动审核中";
        }
        if ("accepted".equals(progress) || "submitted".equals(progress)) {
            return "申诉已受理";
        }
        if ("failed".equals(progress)) {
            return appeal != null && appeal.getFailReason() != null ? appeal.getFailReason() : "申诉失败";
        }
        return progress;
    }

    private static String money(BigDecimal value) {
        if (value == null) {
            return "0.00";
        }
        return value.setScale(2, RoundingMode.HALF_UP).toPlainString();
    }

    private static String idempotencyKey(long driverNo, String tripId) {
        String raw = driverNo + "|trip_appeal|" + tripId;
        try {
            MessageDigest digest = MessageDigest.getInstance("SHA-256");
            return HexFormat.of().formatHex(digest.digest(raw.getBytes(StandardCharsets.UTF_8)));
        } catch (Exception e) {
            return raw;
        }
    }
}
