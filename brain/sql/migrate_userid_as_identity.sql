-- 业务身份统一为 user.userid（UUID）：
-- chat_message / auth_token 的 user_id(BIGINT→PK) 改为 userid(VARCHAR36→user.userid)
USE anima;

-- ---------- chat_message ----------
SET @fk := (
  SELECT CONSTRAINT_NAME FROM information_schema.TABLE_CONSTRAINTS
  WHERE TABLE_SCHEMA='anima' AND TABLE_NAME='chat_message'
    AND CONSTRAINT_TYPE='FOREIGN KEY' AND CONSTRAINT_NAME='fk_chat_user'
  LIMIT 1
);
SET @sql := IF(@fk IS NOT NULL, 'ALTER TABLE chat_message DROP FOREIGN KEY fk_chat_user', 'SELECT 1');
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;

SET @col := (
  SELECT COUNT(*) FROM information_schema.COLUMNS
  WHERE TABLE_SCHEMA='anima' AND TABLE_NAME='chat_message' AND COLUMN_NAME='userid'
);
SET @sql := IF(
  @col = 0,
  'ALTER TABLE chat_message ADD COLUMN userid VARCHAR(36) NULL COMMENT ''用户ID UUID'' AFTER id',
  'SELECT 1'
);
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;

-- 旧 BIGINT user_id → 回填 UUID
SET @old := (
  SELECT COUNT(*) FROM information_schema.COLUMNS
  WHERE TABLE_SCHEMA='anima' AND TABLE_NAME='chat_message' AND COLUMN_NAME='user_id'
);
SET @sql := IF(
  @old > 0,
  'UPDATE chat_message cm INNER JOIN user u ON cm.user_id = u.id SET cm.userid = u.userid WHERE cm.userid IS NULL OR cm.userid = ''''',
  'SELECT 1'
);
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;

DELETE FROM chat_message WHERE userid IS NULL OR userid = '';

ALTER TABLE chat_message MODIFY COLUMN userid VARCHAR(36) NOT NULL COMMENT '用户ID UUID';

SET @sql := IF(
  @old > 0,
  'ALTER TABLE chat_message DROP COLUMN user_id',
  'SELECT 1'
);
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;

SET @idx := (
  SELECT COUNT(*) FROM information_schema.STATISTICS
  WHERE TABLE_SCHEMA='anima' AND TABLE_NAME='chat_message' AND INDEX_NAME='idx_user_session_created'
);
SET @sql := IF(@idx = 0,
  'ALTER TABLE chat_message ADD KEY idx_user_session_created (userid, session_id, created_at)',
  'SELECT 1');
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;

SET @fk2 := (
  SELECT COUNT(*) FROM information_schema.TABLE_CONSTRAINTS
  WHERE TABLE_SCHEMA='anima' AND TABLE_NAME='chat_message'
    AND CONSTRAINT_TYPE='FOREIGN KEY' AND CONSTRAINT_NAME='fk_chat_userid'
);
SET @sql := IF(@fk2 = 0,
  'ALTER TABLE chat_message ADD CONSTRAINT fk_chat_userid FOREIGN KEY (userid) REFERENCES user (userid)',
  'SELECT 1');
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;

-- ---------- auth_token ----------
SET @fk := (
  SELECT CONSTRAINT_NAME FROM information_schema.TABLE_CONSTRAINTS
  WHERE TABLE_SCHEMA='anima' AND TABLE_NAME='auth_token'
    AND CONSTRAINT_TYPE='FOREIGN KEY' AND CONSTRAINT_NAME='fk_token_user'
  LIMIT 1
);
SET @sql := IF(@fk IS NOT NULL, 'ALTER TABLE auth_token DROP FOREIGN KEY fk_token_user', 'SELECT 1');
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;

SET @col := (
  SELECT COUNT(*) FROM information_schema.COLUMNS
  WHERE TABLE_SCHEMA='anima' AND TABLE_NAME='auth_token' AND COLUMN_NAME='userid'
);
SET @sql := IF(
  @col = 0,
  'ALTER TABLE auth_token ADD COLUMN userid VARCHAR(36) NULL COMMENT ''用户ID UUID'' AFTER id',
  'SELECT 1'
);
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;

SET @old := (
  SELECT COUNT(*) FROM information_schema.COLUMNS
  WHERE TABLE_SCHEMA='anima' AND TABLE_NAME='auth_token' AND COLUMN_NAME='user_id'
);
SET @sql := IF(
  @old > 0,
  'UPDATE auth_token t INNER JOIN user u ON t.user_id = u.id SET t.userid = u.userid WHERE t.userid IS NULL OR t.userid = ''''',
  'SELECT 1'
);
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;

DELETE FROM auth_token WHERE userid IS NULL OR userid = '';

ALTER TABLE auth_token MODIFY COLUMN userid VARCHAR(36) NOT NULL COMMENT '用户ID UUID';

SET @sql := IF(
  @old > 0,
  'ALTER TABLE auth_token DROP COLUMN user_id',
  'SELECT 1'
);
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;

SET @idx := (
  SELECT COUNT(*) FROM information_schema.STATISTICS
  WHERE TABLE_SCHEMA='anima' AND TABLE_NAME='auth_token' AND INDEX_NAME='idx_userid_expires'
);
SET @sql := IF(@idx = 0,
  'ALTER TABLE auth_token ADD KEY idx_userid_expires (userid, expires_at)',
  'SELECT 1');
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;

SET @fk2 := (
  SELECT COUNT(*) FROM information_schema.TABLE_CONSTRAINTS
  WHERE TABLE_SCHEMA='anima' AND TABLE_NAME='auth_token'
    AND CONSTRAINT_TYPE='FOREIGN KEY' AND CONSTRAINT_NAME='fk_token_userid'
);
SET @sql := IF(@fk2 = 0,
  'ALTER TABLE auth_token ADD CONSTRAINT fk_token_userid FOREIGN KEY (userid) REFERENCES user (userid)',
  'SELECT 1');
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;
