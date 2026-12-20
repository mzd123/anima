-- 演示前重置：行程判责申诉可重复发起
-- 司机号与 brain/.env 的 LIMBS_TEST_DRIVER_NO 保持一致
USE anima;

DELETE FROM async_task_event;
DELETE FROM async_task;
DELETE FROM trip_appeal;
DELETE FROM async_job;

INSERT INTO driver_trip (
  trip_id, driver_no, start_addr, end_addr, fare,
  penalty_amount, penalty_reason, status, finished_at
) VALUES
  ('TRIP-DEMO-1001', 990290045140, '望京SOHO', '国贸', 38.50,
   20.00, '司机取消扣违约金', 'completed', DATE_SUB(NOW(), INTERVAL 2 HOUR)),
  ('TRIP-DEMO-1002', 990290045140, '中关村', '西二旗', 26.00,
   15.00, '超时取消扣取消费', 'completed', DATE_SUB(NOW(), INTERVAL 1 DAY))
ON DUPLICATE KEY UPDATE
  driver_no = VALUES(driver_no),
  start_addr = VALUES(start_addr),
  end_addr = VALUES(end_addr),
  fare = VALUES(fare),
  penalty_amount = VALUES(penalty_amount),
  penalty_reason = VALUES(penalty_reason),
  status = 'completed',
  finished_at = VALUES(finished_at);

-- 演示中手工插入的同司机行程，一并恢复为可申诉
UPDATE driver_trip
   SET status = 'completed'
 WHERE driver_no = 990290045140
   AND penalty_amount > 0
   AND status IN ('appealing', 'penalty_reversed', 'penalty_kept');

SELECT trip_id, driver_no, start_addr, end_addr, penalty_amount, penalty_reason, status, finished_at
  FROM driver_trip
 WHERE driver_no = 990290045140
 ORDER BY finished_at DESC;
