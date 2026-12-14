-- 已有库升级：用户表 + chat_message.user_id
USE anima;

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

-- 若 chat_message 尚无 user_id，先加可空列再回填/约束
SET @col_exists := (
  SELECT COUNT(*) FROM information_schema.COLUMNS
  WHERE TABLE_SCHEMA = 'anima' AND TABLE_NAME = 'chat_message' AND COLUMN_NAME = 'user_id'
);

SET @sql := IF(
  @col_exists = 0,
  'ALTER TABLE chat_message ADD COLUMN user_id BIGINT UNSIGNED NULL COMMENT ''用户ID'' AFTER id',
  'SELECT 1'
);
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;
