-- Anima schema (MySQL 8.0)
CREATE DATABASE IF NOT EXISTS anima
  DEFAULT CHARACTER SET utf8mb4
  DEFAULT COLLATE utf8mb4_general_ci;

USE anima;

CREATE TABLE IF NOT EXISTS user (
  id              BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '内部主键',
  userid          VARCHAR(36)     NOT NULL COMMENT '用户ID UUID（业务身份；对话/记忆隔离键）',
  username        VARCHAR(64)     NOT NULL COMMENT '登录名',
  password_hash   VARCHAR(255)    NOT NULL COMMENT '密码哈希',
  display_name    VARCHAR(64)     NULL COMMENT '展示名',
  status          TINYINT         NOT NULL DEFAULT 1 COMMENT '1正常 0禁用',
  created_at      DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at      DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uk_userid (userid),
  UNIQUE KEY uk_username (username)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='用户表';

CREATE TABLE IF NOT EXISTS auth_token (
  id              BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '主键',
  userid          VARCHAR(36)     NOT NULL COMMENT '用户ID UUID',
  token           VARCHAR(128)    NOT NULL COMMENT '访问凭证',
  expires_at      DATETIME        NOT NULL COMMENT '过期时间',
  revoked         TINYINT         NOT NULL DEFAULT 0 COMMENT '1已注销',
  created_at      DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
  last_used_at    DATETIME        NULL COMMENT '最近鉴权时间',
  PRIMARY KEY (id),
  UNIQUE KEY uk_token (token),
  KEY idx_userid_expires (userid, expires_at),
  CONSTRAINT fk_token_userid FOREIGN KEY (userid) REFERENCES user (userid)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='登录凭证表（服务端存储，30分钟有效）';

CREATE TABLE IF NOT EXISTS chat_message (
  id              BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '主键',
  userid          VARCHAR(36)     NOT NULL COMMENT '用户ID UUID',
  session_id      VARCHAR(64)     NOT NULL COMMENT '会话ID',
  turn_id         VARCHAR(64)     NOT NULL COMMENT '本轮问答ID',
  role            VARCHAR(16)     NOT NULL COMMENT 'user|assistant|system',
  content         MEDIUMTEXT      NOT NULL COMMENT '消息内容',
  model           VARCHAR(128)    NULL COMMENT '模型名，如 qwen-plus',
  prompt_tokens   INT UNSIGNED    NOT NULL DEFAULT 0 COMMENT '输入token',
  completion_tokens INT UNSIGNED  NOT NULL DEFAULT 0 COMMENT '输出token',
  total_tokens    INT UNSIGNED    NOT NULL DEFAULT 0 COMMENT '总token',
  latency_ms      INT UNSIGNED    NULL COMMENT '耗时毫秒',
  meta_json       TEXT            NULL COMMENT '扩展JSON',
  created_at      DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  PRIMARY KEY (id),
  KEY idx_user_session_created (userid, session_id, created_at),
  KEY idx_session_created (session_id, created_at),
  KEY idx_turn (turn_id),
  KEY idx_created (created_at),
  CONSTRAINT fk_chat_userid FOREIGN KEY (userid) REFERENCES user (userid)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='问答消息记录';

CREATE TABLE IF NOT EXISTS kb_document_meta (
  id                BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '主键',
  title             VARCHAR(255)    NOT NULL COMMENT '展示标题',
  source_name       VARCHAR(512)    NULL COMMENT '原始文件名',
  content_type      VARCHAR(128)    NULL COMMENT 'MIME 或扩展类型',
  size_bytes        BIGINT UNSIGNED NULL COMMENT '文件大小',
  bailian_file_id   VARCHAR(128)    NULL COMMENT '百炼 fileId',
  bailian_job_id    VARCHAR(128)    NULL COMMENT '导入任务 ingestionId',
  index_id          VARCHAR(64)     NOT NULL COMMENT '知识库 index_id',
  status            VARCHAR(32)     NOT NULL DEFAULT 'uploading'
                    COMMENT 'uploading|registered|indexing|published|failed',
  error_message     VARCHAR(1024)   NULL COMMENT '失败原因',
  created_at        DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at        DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  KEY idx_index_status (index_id, status),
  KEY idx_file_id (bailian_file_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='知识文档与百炼映射';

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
