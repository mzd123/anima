package com.anima.vault.web;

import com.anima.vault.kb.KbDocumentMeta;
import com.anima.vault.kb.KbService;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.http.MediaType;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.multipart.MultipartFile;

import java.util.HashMap;
import java.util.List;
import java.util.Map;

/**
 * 知识库运营 HTTP 接口（供 vault-web 调用）。
 * <p>
 * 路径前缀 {@code /api/kb}。需带请求头 {@code X-Vault-Token}（见 AdminAuthFilter）。
 */
@RestController
@RequestMapping("/api/kb")
public class KbController {

    private static final Logger log = LoggerFactory.getLogger(KbController.class);

    /** 知识库领域服务 */
    private final KbService kbService;

    /**
     * @param kbService 注入的 KbService
     */
    public KbController(KbService kbService) {
        this.kbService = kbService;
    }

    /**
     * 文档台账列表。
     * <p>
     * {@code GET /api/kb/documents}
     *
     * @return {ok:true, items:[KbDocumentMeta...]}
     */
    @GetMapping("/documents")
    public Map<String, Object> documents() {
        log.info("[API] → in | GET /api/kb/documents");
        List<KbDocumentMeta> list = kbService.list();
        Map<String, Object> out = new HashMap<>();
        out.put("ok", true);
        out.put("items", list);
        log.info("[API] ← out | GET /api/kb/documents | size={}", list.size());
        return out;
    }

    /**
     * 上传文件并导入知识库。
     * <p>
     * {@code POST /api/kb/upload}，{@code multipart/form-data}：
     * 字段 {@code file} 必填，{@code title} 可选。
     *
     * @param file  上传文件
     * @param title 展示标题，可空
     * @return 服务层返回的 ok/id/fileId/jobId/status
     * @throws Exception 上传或百炼失败时向上抛，由 ApiExceptionHandler 转 JSON
     */
    @PostMapping(value = "/upload", consumes = MediaType.MULTIPART_FORM_DATA_VALUE)
    public Map<String, Object> upload(
            @RequestParam("file") MultipartFile file,
            @RequestParam(value = "title", required = false) String title) throws Exception {
        String name = file == null ? null : file.getOriginalFilename();
        log.info("[API] → in | POST /api/kb/upload | file={} | title={} | size={}",
                name, title, file == null ? -1 : file.getSize());
        Map<String, Object> out = kbService.upload(file, title);
        log.info("[API] ← out | POST /api/kb/upload | ok={} | fileId={} | status={}",
                out.get("ok"), out.get("fileId"), out.get("status"));
        return out;
    }

    /**
     * 知识试检索。
     * <p>
     * {@code POST /api/kb/retrieve}，JSON body：{@code {"query":"..."}}
     *
     * @param body 请求体，至少含 query
     * @return 成功时含 raw 百炼结果；query 空则 ok=false
     */
    @PostMapping("/retrieve")
    public Map<String, Object> retrieve(@RequestBody Map<String, String> body) {
        String query = body == null ? "" : body.getOrDefault("query", "");
        log.info("[API] → in | POST /api/kb/retrieve | query={}", query);
        if (query == null || query.isBlank()) {
            log.warn("[API] ← out | POST /api/kb/retrieve | error=query required");
            return Map.of("ok", false, "error", "query required");
        }
        Map<String, Object> out = kbService.retrieve(query);
        log.info("[API] ← out | POST /api/kb/retrieve | ok={}", out.get("ok"));
        return out;
    }
}
