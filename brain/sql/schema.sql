-- Dawn schema (MySQL 8.0)
CREATE DATABASE IF NOT EXISTS dawn
  DEFAULT CHARACTER SET utf8mb4
  DEFAULT COLLATE utf8mb4_general_ci;

USE dawn;

CREATE TABLE IF NOT EXISTS user (
  id              BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '用户ID',
  username        VARCHAR(64)     NOT NULL COMMENT '登录名',
  password_hash   VARCHAR(255)    NOT NULL COMMENT '密码哈希',
  display_name    VARCHAR(64)     NULL COMMENT '展示名',
  status          TINYINT         NOT NULL DEFAULT 1 COMMENT '1正常 0禁用',
  created_at      DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at      DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uk_username (username)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='用户表';

CREATE TABLE IF NOT EXISTS auth_token (
  id              BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '主键',
  user_id         BIGINT UNSIGNED NOT NULL COMMENT '用户ID',
  token           VARCHAR(128)    NOT NULL COMMENT '访问凭证',
  expires_at      DATETIME        NOT NULL COMMENT '过期时间',
  revoked         TINYINT         NOT NULL DEFAULT 0 COMMENT '1已注销',
  created_at      DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
  last_used_at    DATETIME        NULL COMMENT '最近鉴权时间',
  PRIMARY KEY (id),
  UNIQUE KEY uk_token (token),
  KEY idx_user_expires (user_id, expires_at),
  CONSTRAINT fk_token_user FOREIGN KEY (user_id) REFERENCES user (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='登录凭证表（服务端存储，30分钟有效）';

CREATE TABLE IF NOT EXISTS chat_message (
  id              BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '主键',
  user_id         BIGINT UNSIGNED NOT NULL COMMENT '用户ID',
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
  KEY idx_user_session_created (user_id, session_id, created_at),
  KEY idx_session_created (session_id, created_at),
  KEY idx_turn (turn_id),
  KEY idx_created (created_at),
  CONSTRAINT fk_chat_user FOREIGN KEY (user_id) REFERENCES user (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='问答消息记录';
