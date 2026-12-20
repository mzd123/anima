package com.anima.reality.repo;

import com.anima.reality.mapper.AsyncTaskMapper;
import com.anima.reality.mapper.DriverTripMapper;
import com.anima.reality.mapper.TripAppealMapper;
import com.anima.reality.repo.model.AsyncTaskRow;
import com.anima.reality.repo.model.DriverTripRow;
import com.anima.reality.repo.model.TripAppealRow;
import org.springframework.stereotype.Repository;

import java.math.BigDecimal;
import java.util.List;
import java.util.Optional;

@Repository
public class AppealRepository {

    private final DriverTripMapper driverTripMapper;
    private final TripAppealMapper tripAppealMapper;
    private final AsyncTaskMapper asyncTaskMapper;

    public AppealRepository(DriverTripMapper driverTripMapper,
                            TripAppealMapper tripAppealMapper,
                            AsyncTaskMapper asyncTaskMapper) {
        this.driverTripMapper = driverTripMapper;
        this.tripAppealMapper = tripAppealMapper;
        this.asyncTaskMapper = asyncTaskMapper;
    }

    public Optional<DriverTripRow> findTrip(String tripId) {
        return Optional.ofNullable(driverTripMapper.findById(tripId));
    }

    public Optional<DriverTripRow> findLatestAppealable(long driverNo) {
        return Optional.ofNullable(driverTripMapper.findLatestAppealable(driverNo));
    }

    public Optional<DriverTripRow> findAppealingTrip(long driverNo) {
        return Optional.ofNullable(driverTripMapper.findAppealing(driverNo));
    }

    public int markTripStatus(String tripId, String fromStatus, String toStatus) {
        return driverTripMapper.markStatus(tripId, fromStatus, toStatus);
    }

    public void insertAppeal(String applyId, String tripId, long driverNo, String userid,
                             String reason, String taskId) {
        tripAppealMapper.insertSubmitted(applyId, tripId, driverNo, userid, reason, taskId);
    }

    public Optional<TripAppealRow> findAppeal(String applyId) {
        return Optional.ofNullable(tripAppealMapper.findById(applyId));
    }

    public Optional<TripAppealRow> findAppealByTrip(String tripId) {
        return Optional.ofNullable(tripAppealMapper.findByTripId(tripId));
    }

    public Optional<TripAppealRow> findOpenAppeal(long driverNo) {
        return Optional.ofNullable(tripAppealMapper.findOpenByDriver(driverNo));
    }

    public int markAppealReviewing(String applyId) {
        return tripAppealMapper.markReviewing(applyId);
    }

    public int markAppealApproved(String applyId, BigDecimal amount, String message) {
        return tripAppealMapper.markApproved(applyId, amount, message);
    }

    public int markAppealRejected(String applyId, String message) {
        return tripAppealMapper.markRejected(applyId, message);
    }

    public int markAppealFailed(String applyId, String failReason) {
        return tripAppealMapper.markFailed(applyId, failReason);
    }

    public void insertTask(String taskId, String bizId, long driverNo, String userid, String idem) {
        asyncTaskMapper.insertAccepted(taskId, "trip_appeal", bizId, driverNo, userid, idem);
    }

    public Optional<AsyncTaskRow> findTask(String taskId) {
        return Optional.ofNullable(asyncTaskMapper.findById(taskId));
    }

    public Optional<AsyncTaskRow> findTaskByIdempotency(String key) {
        return Optional.ofNullable(asyncTaskMapper.findByIdempotency(key));
    }

    public List<AsyncTaskRow> listOpenTasks() {
        return asyncTaskMapper.listOpen();
    }

    public int markTaskWorking(String taskId) {
        return asyncTaskMapper.markWorking(taskId);
    }

    public int markTaskCompleted(String taskId, String progress, String resultJson) {
        return asyncTaskMapper.markCompleted(taskId, progress, resultJson);
    }

    public int markTaskFailed(String taskId, String error) {
        return asyncTaskMapper.markFailed(taskId, error);
    }

    public void insertEvent(String taskId, String applyId, String fromStatus, String toStatus, String message) {
        asyncTaskMapper.insertEvent(taskId, applyId, fromStatus, toStatus, message);
    }
}
