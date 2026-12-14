-- 知识文档元数据（向量与切块在百炼；本表只做运营映射）
USE anima;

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
