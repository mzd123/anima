package com.anima.vault.config;

import org.springframework.boot.context.properties.ConfigurationProperties;

/**
 * 百炼（文档知识库 + 原生记忆库）相关配置。
 * <p>
 * 绑定前缀 {@code anima.bailian.*}，值来自 {@code application.yml} 或环境变量
 * （如 {@code BAILIAN_KB_API_KEY}）。知识库 Key 与记忆库 Key 必须分开，勿混用。
 * <p>
 * 启动时只读本地配置，不会探测远端库是否存在。
 */
@ConfigurationProperties(prefix = "anima.bailian")
public class BailianProperties {

    /** 业务空间 ID，用于拼 MAAS 地址：https://{workspaceId}.cn-beijing.maas.aliyuncs.com */
    private String workspaceId = "";

    /** 文档知识库专用 API Key（Bearer sk-...）；空或占位 sk-xxx 视为未配置 */
    private String kbApiKey = "";

    /** 知识管理里的知识库 ID（index_id），如 mlgdd5ato1；不是侧栏「知识检索」的 aid- */
    private String kbIndexId = "";

    /** 上传文件进数据中心时的类目 ID；默认 default，控制台有真实 cate_ 时请覆盖 */
    private String kbCategoryId = "default";

    /** 记忆库专用 API Key；与 kbApiKey 分开 */
    private String memoryApiKey = "";

    /** 记忆库 ID（控制台「记忆库」详情页复制） */
    private String memoryLibraryId = "";

    /** 知识试检索默认召回条数（rerank_top_n），会夹到 1~20 */
    private int kbTopK = 5;

    /** 记忆试检索默认 top_k */
    private int memoryTopK = 8;

    /** 记忆检索最低分阈值（plan=pro 时生效） */
    private double memoryMinScore = 0.55;

    /** @return 业务空间 ID */
    public String getWorkspaceId() {
        return workspaceId;
    }

    /** @param workspaceId 业务空间 ID */
    public void setWorkspaceId(String workspaceId) {
        this.workspaceId = workspaceId;
    }

    /** @return 知识库 API Key */
    public String getKbApiKey() {
        return kbApiKey;
    }

    /** @param kbApiKey 知识库 API Key */
    public void setKbApiKey(String kbApiKey) {
        this.kbApiKey = kbApiKey;
    }

    /** @return 知识库 index_id */
    public String getKbIndexId() {
        return kbIndexId;
    }

    /** @param kbIndexId 知识库 index_id */
    public void setKbIndexId(String kbIndexId) {
        this.kbIndexId = kbIndexId;
    }

    /** @return 上传用类目 ID */
    public String getKbCategoryId() {
        return kbCategoryId;
    }

    /** @param kbCategoryId 上传用类目 ID */
    public void setKbCategoryId(String kbCategoryId) {
        this.kbCategoryId = kbCategoryId;
    }

    /** @return 记忆库 API Key */
    public String getMemoryApiKey() {
        return memoryApiKey;
    }

    /** @param memoryApiKey 记忆库 API Key */
    public void setMemoryApiKey(String memoryApiKey) {
        this.memoryApiKey = memoryApiKey;
    }

    /** @return 记忆库 ID */
    public String getMemoryLibraryId() {
        return memoryLibraryId;
    }

    /** @param memoryLibraryId 记忆库 ID */
    public void setMemoryLibraryId(String memoryLibraryId) {
        this.memoryLibraryId = memoryLibraryId;
    }

    /** @return 知识检索默认条数 */
    public int getKbTopK() {
        return kbTopK;
    }

    /** @param kbTopK 知识检索默认条数 */
    public void setKbTopK(int kbTopK) {
        this.kbTopK = kbTopK;
    }

    /** @return 记忆检索默认条数 */
    public int getMemoryTopK() {
        return memoryTopK;
    }

    /** @param memoryTopK 记忆检索默认条数 */
    public void setMemoryTopK(int memoryTopK) {
        this.memoryTopK = memoryTopK;
    }

    /** @return 记忆检索最低分 */
    public double getMemoryMinScore() {
        return memoryMinScore;
    }

    /** @param memoryMinScore 记忆检索最低分 */
    public void setMemoryMinScore(double memoryMinScore) {
        this.memoryMinScore = memoryMinScore;
    }

    /**
     * 拼 MAAS 网关根地址（知识 Retrieve / 上传 / 记忆 add·search 用）。
     * 删除记忆节点不走此地址，见 {@link com.anima.vault.bailian.BailianMemoryClient#deleteNode}。
     *
     * @return 形如 https://llm-xxx.cn-beijing.maas.aliyuncs.com
     */
    public String maasBaseUrl() {
        return "https://" + workspaceId.trim() + ".cn-beijing.maas.aliyuncs.com";
    }
}
