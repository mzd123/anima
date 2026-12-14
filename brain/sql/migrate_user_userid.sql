-- 已有库升级：user.userid（UUID，供百炼记忆库隔离）
USE anima;

SET @col_exists := (
  SELECT COUNT(*) FROM information_schema.COLUMNS
  WHERE TABLE_SCHEMA = 'anima' AND TABLE_NAME = 'user' AND COLUMN_NAME = 'userid'
);

SET @sql := IF(
  @col_exists = 0,
  'ALTER TABLE user ADD COLUMN userid VARCHAR(36) NULL COMMENT ''对外用户标识 UUID（记忆库隔离键）'' AFTER id',
  'SELECT 1'
);
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;

-- 已有行回填 UUID（MySQL UUID() 含连字符，长度 36）
UPDATE user SET userid = UUID() WHERE userid IS NULL OR userid = '';

-- 收紧约束
ALTER TABLE user MODIFY COLUMN userid VARCHAR(36) NOT NULL COMMENT '对外用户标识 UUID（记忆库隔离键）';

SET @uk_exists := (
  SELECT COUNT(*) FROM information_schema.STATISTICS
  WHERE TABLE_SCHEMA = 'anima' AND TABLE_NAME = 'user' AND INDEX_NAME = 'uk_userid'
);
SET @sql := IF(
  @uk_exists = 0,
  'ALTER TABLE user ADD UNIQUE KEY uk_userid (userid)',
  'SELECT 1'
);
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;
