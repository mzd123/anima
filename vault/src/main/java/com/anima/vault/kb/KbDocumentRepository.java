package com.anima.vault.kb;

import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.core.RowMapper;
import org.springframework.jdbc.support.GeneratedKeyHolder;
import org.springframework.jdbc.support.KeyHolder;
import org.springframework.stereotype.Repository;

import java.sql.PreparedStatement;
import java.sql.Statement;
import java.sql.Timestamp;
import java.util.List;

/**
 * {@code kb_document_meta} 表访问层（JdbcTemplate，无 JPA）。
 * <p>
 * 提供列表、插入 uploading、以及状态流转：indexing / published / failed。
 */
@Repository
public class KbDocumentRepository {

    /** Spring JDBC 模板，执行 SQL */
    private final JdbcTemplate jdbc;

    /**
     * ResultSet → {@link KbDocumentMeta} 行映射。
     * {@code rs.wasNull()} 用于区分 size_bytes 真正为 NULL 与数值 0。
     */
    private static final RowMapper<KbDocumentMeta> MAPPER = (rs, rowNum) -> {
        KbDocumentMeta m = new KbDocumentMeta();
        m.setId(rs.getLong("id"));
        m.setTitle(rs.getString("title"));
        m.setSourceName(rs.getString("source_name"));
        m.setContentType(rs.getString("content_type"));
        long size = rs.getLong("size_bytes");
        m.setSizeBytes(rs.wasNull() ? null : size);
        m.setBailianFileId(rs.getString("bailian_file_id"));
        m.setBailianJobId(rs.getString("bailian_job_id"));
        m.setIndexId(rs.getString("index_id"));
        m.setStatus(rs.getString("status"));
        m.setErrorMessage(rs.getString("error_message"));
        Timestamp c = rs.getTimestamp("created_at");
        Timestamp u = rs.getTimestamp("updated_at");
        if (c != null) {
            m.setCreatedAt(c.toLocalDateTime());
        }
        if (u != null) {
            m.setUpdatedAt(u.toLocalDateTime());
        }
        return m;
    };

    /**
     * @param jdbc Spring 注入的 JdbcTemplate（连 anima 库）
     */
    public KbDocumentRepository(JdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    /**
     * 最近 200 条文档台账（新在前），供运营列表页。
     *
     * @return meta 列表
     */
    public List<KbDocumentMeta> listAll() {
        return jdbc.query(
                "SELECT * FROM kb_document_meta ORDER BY id DESC LIMIT 200",
                MAPPER);
    }

    /**
     * 上传开始时插入一行，状态固定为 {@code uploading}，返回自增主键。
     *
     * @param title       展示标题
     * @param sourceName  原始文件名
     * @param contentType MIME
     * @param size        字节大小
     * @param indexId     目标知识库 ID
     * @return 新行 id；拿不到主键时返回 0
     */
    public long insertUploading(String title, String sourceName, String contentType, long size, String indexId) {
        KeyHolder keys = new GeneratedKeyHolder();
        jdbc.update(con -> {
            PreparedStatement ps = con.prepareStatement(
                    "INSERT INTO kb_document_meta (title, source_name, content_type, size_bytes, index_id, status) "
                            + "VALUES (?,?,?,?,?, 'uploading')",
                    Statement.RETURN_GENERATED_KEYS);
            ps.setString(1, title);
            ps.setString(2, sourceName);
            ps.setString(3, contentType);
            ps.setLong(4, size);
            ps.setString(5, indexId);
            return ps;
        }, keys);
        Number key = keys.getKey();
        return key == null ? 0L : key.longValue();
    }

    /**
     * 百炼上传成功后：写入 fileId/jobId，状态改为 indexing，清空错误信息。
     *
     * @param id     本地主键
     * @param fileId 百炼 fileId
     * @param jobId  导入任务 ID
     */
    public void markIndexing(long id, String fileId, String jobId) {
        jdbc.update(
                "UPDATE kb_document_meta SET bailian_file_id=?, bailian_job_id=?, status='indexing', error_message=NULL WHERE id=?",
                fileId, jobId, id);
    }

    /**
     * 标记为已发布（当前实现在提交导入任务后立即调用；真实解析仍可能在百炼异步进行）。
     *
     * @param id 本地主键
     */
    public void markPublished(long id) {
        jdbc.update(
                "UPDATE kb_document_meta SET status='published', error_message=NULL WHERE id=?",
                id);
    }

    /**
     * 标记失败并写入错误信息（截断到约 1000 字符，适配列宽）。
     *
     * @param id    本地主键
     * @param error 异常消息，可为 null
     */
    public void markFailed(long id, String error) {
        String msg = error == null ? "" : error;
        if (msg.length() > 1000) {
            msg = msg.substring(0, 1000);
        }
        jdbc.update(
                "UPDATE kb_document_meta SET status='failed', error_message=? WHERE id=?",
                msg, id);
    }
}
