-- 行程判责申诉 + 异步任务进度（已有库可重复执行）
USE anima;

CREATE TABLE IF NOT EXISTS driver_trip (
  trip_id           VARCHAR(64)     NOT NULL COMMENT '行程单号',
  driver_no         BIGINT          NOT NULL,
  start_addr        VARCHAR(128)    NOT NULL,
  end_addr          VARCHAR(128)    NOT NULL,
  fare              DECIMAL(10,2)   NOT NULL COMMENT '行程收入',
  penalty_amount    DECIMAL(10,2)   NOT NULL DEFAULT 0 COMMENT '违约金/取消费扣罚',
  penalty_reason    VARCHAR(128)    NULL COMMENT '如 司机取消扣违约金',
  status            VARCHAR(32)     NOT NULL COMMENT 'completed|appealing|penalty_reversed|penalty_kept',
  finished_at       DATETIME        NOT NULL,
  created_at        DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at        DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (trip_id),
  KEY idx_driver_finished (driver_no, finished_at),
  KEY idx_status (status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='司机行程与扣罚';

CREATE TABLE IF NOT EXISTS trip_appeal (
  apply_id          VARCHAR(64)     NOT NULL COMMENT '申诉单号',
  trip_id           VARCHAR(64)     NOT NULL,
  driver_no         BIGINT          NOT NULL,
  userid            VARCHAR(36)     NOT NULL COMMENT '对话用户 UUID',
  reason            VARCHAR(255)    NOT NULL COMMENT '司机申诉理由',
  status            VARCHAR(32)     NOT NULL COMMENT 'submitted|reviewing|approved|rejected|failed',
  result_amount     DECIMAL(10,2)   NULL COMMENT '通过后补回金额',
  result_message    VARCHAR(255)    NULL COMMENT '通过或驳回说明',
  fail_reason       VARCHAR(255)    NULL,
  task_id           VARCHAR(64)     NULL COMMENT '关联 async_task.task_id',
  created_at        DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at        DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  finished_at       DATETIME        NULL,
  PRIMARY KEY (apply_id),
  UNIQUE KEY uk_trip_open (trip_id),
  KEY idx_driver_created (driver_no, created_at),
  KEY idx_status (status),
  KEY idx_task (task_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='行程判责申诉单';

CREATE TABLE IF NOT EXISTS async_task (
  task_id           VARCHAR(64)     NOT NULL COMMENT '任务句柄',
  task_type         VARCHAR(32)     NOT NULL COMMENT 'trip_appeal',
  biz_id            VARCHAR(64)     NOT NULL COMMENT '业务单号，申诉时=apply_id',
  driver_no         BIGINT          NOT NULL,
  userid            VARCHAR(36)     NOT NULL,
  idempotency_key   VARCHAR(128)    NOT NULL COMMENT '同一意图未终态不重复开任务',
  status            VARCHAR(32)     NOT NULL COMMENT 'accepted|working|completed|failed',
  progress          VARCHAR(32)     NOT NULL COMMENT 'accepted|reviewing|approved|rejected|failed',
  result_json       JSON            NULL COMMENT '终态结果，如 trip_id/approved/result_amount',
  error             VARCHAR(512)    NULL,
  created_at        DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
  started_at        DATETIME        NULL COMMENT '进入 working 的时间',
  finished_at       DATETIME        NULL COMMENT 'completed/failed 时间',
  updated_at        DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (task_id),
  UNIQUE KEY uk_idempotency (idempotency_key),
  KEY idx_biz (task_type, biz_id),
  KEY idx_driver_status (driver_no, status),
  KEY idx_status_updated (status, updated_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='reality 异步任务';

CREATE TABLE IF NOT EXISTS async_task_event (
  id              BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  task_id         VARCHAR(64)     NOT NULL,
  apply_id        VARCHAR(64)     NOT NULL,
  from_status     VARCHAR(32)     NULL,
  to_status       VARCHAR(32)     NOT NULL COMMENT 'submitted|reviewing|approved|rejected|failed',
  message         VARCHAR(255)    NOT NULL COMMENT '已受理|自动审核中|申诉通过|申诉驳回|失败原因',
  created_at      DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  KEY idx_task_created (task_id, created_at),
  KEY idx_apply_created (apply_id, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='异步任务进度流水';

INSERT INTO driver_trip (
  trip_id, driver_no, start_addr, end_addr, fare,
  penalty_amount, penalty_reason, status, finished_at
) VALUES
  ('TRIP-DEMO-1001', 990290045140, '望京SOHO', '国贸', 38.50,
   20.00, '司机取消扣违约金', 'completed', DATE_SUB(NOW(), INTERVAL 2 HOUR)),
  ('TRIP-DEMO-1002', 990290045140, '中关村', '西二旗', 26.00,
   15.00, '超时取消扣取消费', 'completed', DATE_SUB(NOW(), INTERVAL 1 DAY))
ON DUPLICATE KEY UPDATE
  trip_id = trip_id;
