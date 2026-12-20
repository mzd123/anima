-- brain 本轮异步等待（已有库可重复执行）
USE anima;

CREATE TABLE IF NOT EXISTS async_job (
  id                BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  task_id           VARCHAR(64)     NOT NULL COMMENT 'reality 返回的任务句柄',
  userid            VARCHAR(36)     NOT NULL,
  session_id        VARCHAR(64)     NOT NULL,
  turn_id           VARCHAR(64)     NOT NULL,
  tool_name         VARCHAR(64)     NOT NULL COMMENT 'tripAppeal',
  idempotency_key   VARCHAR(128)    NOT NULL,
  status            VARCHAR(32)     NOT NULL COMMENT 'accepted|working|completed|failed|wait_timeout',
  last_progress     VARCHAR(32)     NULL COMMENT '最近一次从 reality 查到的 progress',
  result_json       JSON            NULL,
  error             VARCHAR(512)    NULL,
  run_checkpoint    JSON            NULL COMMENT '未完成 ReAct 的消息与 pending tool_call',
  created_at        DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
  deadline_at       DATETIME        NOT NULL COMMENT '本轮等待截止，提交时刻+5分钟',
  updated_at        DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uk_task (task_id),
  UNIQUE KEY uk_session_idem (session_id, idempotency_key),
  KEY idx_session_status (session_id, status),
  KEY idx_user_created (userid, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='brain 本轮异步等待';
