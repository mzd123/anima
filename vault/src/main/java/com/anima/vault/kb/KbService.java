package com.anima.vault.kb;

import com.anima.vault.bailian.BailianKbClient;
import com.anima.vault.config.BailianProperties;
import com.fasterxml.jackson.databind.JsonNode;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Service;
import org.springframework.web.multipart.MultipartFile;

import java.util.HashMap;
import java.util.List;
import java.util.Map;

/**
 * 知识库运营领域服务：列表、上传导入、试检索。
 * <p>
 * 编排 {@link KbDocumentRepository}（本地台账）与 {@link BailianKbClient}（远端百炼）。
 */
@Service
public class KbService {

    private static final Logger log = LoggerFactory.getLogger(KbService.class);

    /** 本地 meta 表读写 */
    private final KbDocumentRepository repo;

    /** 百炼知识库 HTTP 客户端 */
    private final BailianKbClient kbClient;

    /** 配置（取 indexId、topK 等） */
    private final BailianProperties props;

    /**
     * @param repo     meta 仓库
     * @param kbClient 百炼 KB 客户端
     * @param props    百炼配置
     */
    public KbService(KbDocumentRepository repo, BailianKbClient kbClient, BailianProperties props) {
        this.repo = repo;
        this.kbClient = kbClient;
        this.props = props;
    }

    /**
     * 列出本地文档台账（供前端表格）。
     *
     * @return meta 列表
     */
    public List<KbDocumentMeta> list() {
        return repo.listAll();
    }

    /**
     * 上传文件：先写 uploading 行 → 调百炼四步导入 → 更新 indexing/published；失败 markFailed。
     *
     * @param file  multipart 文件，不可空
     * @param title 可选展示标题；空则用文件名
     * @return {ok, id, fileId, jobId, status}
     * @throws Exception 校验失败或百炼链路失败（失败时本地行已标 failed）
     */
    public Map<String, Object> upload(MultipartFile file, String title) throws Exception {
        if (file == null || file.isEmpty()) {
            throw new IllegalArgumentException("file required");
        }
        String name = file.getOriginalFilename() == null ? "upload.bin" : file.getOriginalFilename();
        String display = (title == null || title.isBlank()) ? name : title.trim();
        // 先落库，保证失败也能在列表里看到一条 failed 记录
        long id = repo.insertUploading(
                display,
                name,
                file.getContentType(),
                file.getSize(),
                props.getKbIndexId());
        log.info("[业务] upload meta created | id={} | title={} | indexId={}", id, display, props.getKbIndexId());
        try {
            Map<String, Object> bailian = kbClient.uploadAndIndex(name, file.getBytes());
            String fileId = String.valueOf(bailian.get("fileId"));
            String jobId = bailian.get("jobId") == null ? "" : String.valueOf(bailian.get("jobId"));
            repo.markIndexing(id, fileId, jobId);
            // 导入在百炼侧异步；此处先标 published，便于运营继续试检索
            // （若需严格等任务完成，可后续轮询 GetIndexJobStatus）
            repo.markPublished(id);
            log.info("[业务] upload done | id={} | fileId={} | jobId={}", id, fileId, jobId);
            Map<String, Object> out = new HashMap<>();
            out.put("ok", true);
            out.put("id", id);
            out.put("fileId", fileId);
            out.put("jobId", jobId);
            out.put("status", "published");
            return out;
        } catch (Exception e) {
            log.error("[业务] upload failed | id={} | err={}", id, e.getMessage());
            repo.markFailed(id, e.getMessage());
            throw e;
        }
    }

    /**
     * 知识试检索：直接调百炼 Retrieve，原样包一层返回前端。
     *
     * @param query 查询文本
     * @return Map，含 ok=true 与 raw（百炼原始 JSON）
     */
    public Map<String, Object> retrieve(String query) {
        JsonNode node = kbClient.retrieve(query, props.getKbTopK());
        Map<String, Object> out = new HashMap<>();
        out.put("ok", true);
        out.put("raw", node);
        return out;
    }
}
