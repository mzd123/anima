package com.anima.vault.kb;

import java.time.LocalDateTime;

/**
 * 知识文档运营台账（对应表 {@code kb_document_meta}）。
 * <p>
 * 不存文档正文、不存向量；只记「传过什么、百炼 file/job、当前状态」。
 * 真正切块与检索在百炼知识库侧。
 */
public class KbDocumentMeta {

    /** 本地主键，自增 */
    private Long id;

    /** 运营展示标题（上传时可自定义；默认用文件名） */
    private String title;

    /** 原始上传文件名 */
    private String sourceName;

    /** MIME 或扩展类型，如 application/pdf */
    private String contentType;

    /** 文件字节大小；可空 */
    private Long sizeBytes;

    /** 百炼数据中心 fileId（addFile 返回），用于对账/排错 */
    private String bailianFileId;

    /** 百炼导入任务 ID（ingestionId / jobId），用于查导入进度 */
    private String bailianJobId;

    /** 导入目标知识库 index_id（与配置 BAILIAN_KB_INDEX_ID 一致） */
    private String indexId;

    /**
     * 本地状态机：
     * uploading → indexing → published | failed
     */
    private String status;

    /** 失败原因（截断后入库）；成功时一般为 null */
    private String errorMessage;

    /** 行创建时间 */
    private LocalDateTime createdAt;

    /** 行最近更新时间 */
    private LocalDateTime updatedAt;

    /** @return 本地主键 */
    public Long getId() {
        return id;
    }

    /** @param id 本地主键 */
    public void setId(Long id) {
        this.id = id;
    }

    /** @return 展示标题 */
    public String getTitle() {
        return title;
    }

    /** @param title 展示标题 */
    public void setTitle(String title) {
        this.title = title;
    }

    /** @return 原始文件名 */
    public String getSourceName() {
        return sourceName;
    }

    /** @param sourceName 原始文件名 */
    public void setSourceName(String sourceName) {
        this.sourceName = sourceName;
    }

    /** @return Content-Type */
    public String getContentType() {
        return contentType;
    }

    /** @param contentType Content-Type */
    public void setContentType(String contentType) {
        this.contentType = contentType;
    }

    /** @return 文件大小（字节） */
    public Long getSizeBytes() {
        return sizeBytes;
    }

    /** @param sizeBytes 文件大小（字节） */
    public void setSizeBytes(Long sizeBytes) {
        this.sizeBytes = sizeBytes;
    }

    /** @return 百炼 fileId */
    public String getBailianFileId() {
        return bailianFileId;
    }

    /** @param bailianFileId 百炼 fileId */
    public void setBailianFileId(String bailianFileId) {
        this.bailianFileId = bailianFileId;
    }

    /** @return 百炼导入任务 ID */
    public String getBailianJobId() {
        return bailianJobId;
    }

    /** @param bailianJobId 百炼导入任务 ID */
    public void setBailianJobId(String bailianJobId) {
        this.bailianJobId = bailianJobId;
    }

    /** @return 知识库 index_id */
    public String getIndexId() {
        return indexId;
    }

    /** @param indexId 知识库 index_id */
    public void setIndexId(String indexId) {
        this.indexId = indexId;
    }

    /** @return 状态 uploading|indexing|published|failed */
    public String getStatus() {
        return status;
    }

    /** @param status 状态 */
    public void setStatus(String status) {
        this.status = status;
    }

    /** @return 失败原因 */
    public String getErrorMessage() {
        return errorMessage;
    }

    /** @param errorMessage 失败原因 */
    public void setErrorMessage(String errorMessage) {
        this.errorMessage = errorMessage;
    }

    /** @return 创建时间 */
    public LocalDateTime getCreatedAt() {
        return createdAt;
    }

    /** @param createdAt 创建时间 */
    public void setCreatedAt(LocalDateTime createdAt) {
        this.createdAt = createdAt;
    }

    /** @return 更新时间 */
    public LocalDateTime getUpdatedAt() {
        return updatedAt;
    }

    /** @param updatedAt 更新时间 */
    public void setUpdatedAt(LocalDateTime updatedAt) {
        this.updatedAt = updatedAt;
    }
}
