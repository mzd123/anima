package com.anima.vault.bailian;

import com.anima.vault.config.BailianProperties;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.http.MediaType;
import org.springframework.stereotype.Component;
import org.springframework.web.client.RestClient;

import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.security.MessageDigest;
import java.util.Base64;
import java.util.HashMap;
import java.util.Iterator;
import java.util.List;
import java.util.Map;

/**
 * 百炼「文档知识库」HTTP 客户端。
 * <p>
 * 能力：
 * <ul>
 *   <li>{@link #retrieve} — 语义检索（运营试检索 / 与 brain 同接口）</li>
 *   <li>{@link #uploadAndIndex} — 租约上传 → 注册文件 → 提交导入任务</li>
 * </ul>
 * 鉴权：知识库专用 API Key（Bearer）。切块与向量化由百炼完成，本类只传文件与触发导入。
 */
@Component
public class BailianKbClient {

    private static final Logger log = LoggerFactory.getLogger(BailianKbClient.class);

    /** 百炼配置（workspace / key / indexId / category 等） */
    private final BailianProperties props;

    /** 用于 JSON POST 的 RestClient 建造器 */
    private final RestClient.Builder restClientBuilder;

    /** JSON 序列化 / 反序列化 */
    private final ObjectMapper mapper;

    /** 用于 OSS 预签名 URL 的二进制 PUT（RestClient 不便传原始字节时用 JDK HttpClient） */
    private final HttpClient httpClient = HttpClient.newHttpClient();

    /**
     * @param props              百炼配置
     * @param restClientBuilder  RestClient 建造器 Bean
     * @param mapper             Jackson ObjectMapper
     */
    public BailianKbClient(
            BailianProperties props,
            RestClient.Builder restClientBuilder,
            ObjectMapper mapper) {
        this.props = props;
        this.restClientBuilder = restClientBuilder;
        this.mapper = mapper;
    }

    /**
     * 本地是否配齐知识库调用条件（不 ping 远端）。
     *
     * @return workspace、真实 Key、indexId 都具备时为 true
     */
    public boolean configured() {
        String key = props.getKbApiKey() == null ? "" : props.getKbApiKey().trim();
        return notBlank(props.getWorkspaceId())
                && notBlank(key)
                && !"sk-xxx".equals(key)
                && notBlank(props.getKbIndexId());
    }

    /**
     * 对配置的知识库做语义检索。
     *
     * @param query 查询文本
     * @param topK  重排后返回条数；null 则用配置 kbTopK
     * @return 百炼原始 JSON（含 data.nodes）
     * @throws IllegalStateException 未配置或 HTTP 失败
     */
    public JsonNode retrieve(String query, Integer topK) {
        requireConfigured();
        int n = topK != null ? topK : props.getKbTopK();
        Map<String, Object> body = new HashMap<>();
        body.put("index_id", props.getKbIndexId().trim());
        body.put("query", query);
        body.put("rerank_top_n", Math.max(1, Math.min(n, 20)));
        return postJson(
                props.maasBaseUrl() + "/api/v1/indices/rag/index/retrieve",
                props.getKbApiKey(),
                body);
    }

    /**
     * 上传文件并提交知识库导入任务。
     * <p>
     * 四步：
     * <ol>
     *   <li>applyFileUploadLease — 申请租约，拿到 leaseId + OSS URL</li>
     *   <li>HTTP PUT — 把文件字节写到预签名 URL</li>
     *   <li>addFile — 用 leaseId 注册到数据中心，拿到 fileId</li>
     *   <li>job/create — 把 fileId 追加进知识库，拿到 ingestionId（jobId）</li>
     * </ol>
     *
     * @param fileName 原始文件名（含后缀，须与实际上传一致）
     * @param bytes    文件二进制内容
     * @return map 含 fileId、jobId，以及各步原始 JSON（lease/add/job）
     * @throws Exception 任一步失败时抛出
     */
    public Map<String, Object> uploadAndIndex(String fileName, byte[] bytes) throws Exception {
        requireConfigured();
        String category = props.getKbCategoryId() == null || props.getKbCategoryId().isBlank()
                ? "default"
                : props.getKbCategoryId().trim();

        // 官方要求 contentMd5 为文件 MD5 的 Base64
        String md5B64 = Base64.getEncoder().encodeToString(MessageDigest.getInstance("MD5").digest(bytes));
        Map<String, Object> leaseReq = new HashMap<>();
        leaseReq.put("category", category);
        leaseReq.put("fileName", fileName);
        leaseReq.put("sizeBytes", String.valueOf(bytes.length)); // 必须字符串
        leaseReq.put("contentMd5", md5B64);

        JsonNode lease = postJson(
                props.maasBaseUrl() + "/api/v1/connector/dash/applyFileUploadLease",
                props.getKbApiKey(),
                leaseReq);
        JsonNode data = lease.path("data");
        String leaseId = text(data, "leaseId");
        JsonNode param = data.path("param");
        String uploadUrl = text(param, "url");
        if (leaseId.isEmpty() || uploadUrl.isEmpty()) {
            throw new IllegalStateException("applyFileUploadLease missing leaseId/url: " + lease);
        }

        // 第二步：严格只用租约 param.headers（含 Content-Type / x-bailian-extra）。
        // 切勿再附带 multipart 的 Content-Type（如 text/markdown），否则 OxSS 预签名
        // StringToSign 对不上 → 403 SignatureDoesNotMatch。
        HttpRequest.Builder putBuilder = HttpRequest.newBuilder(URI.create(uploadUrl))
                .PUT(HttpRequest.BodyPublishers.ofByteArray(bytes));
        JsonNode headersNode = param.path("headers");
        if (headersNode.isObject()) {
            Iterator<Map.Entry<String, JsonNode>> fields = headersNode.fields();
            while (fields.hasNext()) {
                Map.Entry<String, JsonNode> e = fields.next();
                String v = e.getValue().asText("");
                if (!v.isEmpty()) {
                    putBuilder.header(e.getKey(), v);
                }
            }
        }
        HttpResponse<String> putResp = httpClient.send(putBuilder.build(), HttpResponse.BodyHandlers.ofString());
        if (putResp.statusCode() >= 300) {
            throw new IllegalStateException("OSS PUT failed status=" + putResp.statusCode() + " body=" + putResp.body());
        }

        // 第三步：注册文件到数据中心
        Map<String, Object> addReq = new HashMap<>();
        addReq.put("leaseId", leaseId);
        addReq.put("category", category);
        addReq.put("categoryType", "UNSTRUCTURED");
        addReq.put("parser", "AUTO_SELECT");
        JsonNode addResp = postJson(
                props.maasBaseUrl() + "/api/v1/connector/dash/addFile",
                props.getKbApiKey(),
                addReq);
        String fileId = text(addResp.path("data"), "fileId");
        if (fileId.isEmpty()) {
            fileId = text(addResp.path("data"), "FileId");
        }
        if (fileId.isEmpty()) {
            throw new IllegalStateException("addFile missing fileId: " + addResp);
        }

        // 第四步：提交「按文件导入知识库」任务（异步，完成后才可检索到）
        Map<String, Object> jobReq = new HashMap<>();
        jobReq.put("indexId", props.getKbIndexId().trim());
        jobReq.put("sourceType", "DATA_CENTER_FILE");
        jobReq.put("docIds", List.of(fileId));
        JsonNode jobResp = postJson(
                props.maasBaseUrl() + "/api/v1/indices/rag/index/job/create",
                props.getKbApiKey(),
                jobReq);
        String jobId = text(jobResp.path("data"), "ingestionId");
        if (jobId.isEmpty()) {
            jobId = text(jobResp.path("data"), "id");
        }

        Map<String, Object> out = new HashMap<>();
        out.put("fileId", fileId);
        out.put("jobId", jobId);
        out.put("lease", lease);
        out.put("add", addResp);
        out.put("job", jobResp);
        log.info("[kb] uploaded fileId={} jobId={}", fileId, jobId);
        return out;
    }

    /** 未配置则抛 IllegalStateException，避免打出无效请求。 */
    private void requireConfigured() {
        if (!configured()) {
            throw new IllegalStateException("Bailian KB not configured (workspace/key/index_id)");
        }
    }

    /**
     * 统一 JSON POST（Bearer）。
     *
     * @param url    完整 URL
     * @param apiKey 知识库 Key
     * @param body   将序列化为 JSON 的对象
     * @return 响应 JsonNode
     */
    private JsonNode postJson(String url, String apiKey, Object body) {
        try {
            String json = mapper.writeValueAsString(body);
            String resp = restClientBuilder.build()
                    .post()
                    .uri(url)
                    .contentType(MediaType.APPLICATION_JSON)
                    .header("Authorization", "Bearer " + apiKey.trim())
                    .body(json)
                    .retrieve()
                    .body(String.class);
            return mapper.readTree(resp == null ? "{}" : resp);
        } catch (Exception e) {
            throw new IllegalStateException("Bailian HTTP failed: " + url + " — " + e.getMessage(), e);
        }
    }

    /**
     * 安全取 JSON 字符串字段；缺失则空串。
     *
     * @param node  父节点
     * @param field 字段名
     * @return 文本或 ""
     */
    private static String text(JsonNode node, String field) {
        if (node == null || node.isMissingNode()) {
            return "";
        }
        JsonNode v = node.get(field);
        return v == null || v.isNull() ? "" : v.asText("");
    }

    /** @return 非 null 且非空白 */
    private static boolean notBlank(String s) {
        return s != null && !s.isBlank();
    }
}
