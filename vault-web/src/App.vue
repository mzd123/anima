<script setup>
import { onMounted, ref } from 'vue'
import { api, getToken, setToken } from './api/client'

const tab = ref('docs')
const token = ref(getToken())
const error = ref('')
const notice = ref('')

const docs = ref([])
const uploadFile = ref(null)
const uploadTitle = ref('')

const kbQuery = ref('')
const kbResult = ref(null)

const memUserId = ref('1')
const memQuery = ref('')
const memResult = ref(null)
const memContent = ref('')
const lastNodeId = ref('')

function saveToken() {
  setToken(token.value)
  notice.value = 'Token 已保存'
}

async function refreshDocs() {
  error.value = ''
  const data = await api.listDocs()
  docs.value = data.items || []
}

async function doUpload() {
  error.value = ''
  notice.value = ''
  if (!uploadFile.value) {
    error.value = '请选择文件'
    return
  }
  try {
    const data = await api.upload(uploadFile.value, uploadTitle.value)
    notice.value = `上传成功 fileId=${data.fileId}`
    await refreshDocs()
  } catch (e) {
    error.value = e.message || String(e)
  }
}

async function doRetrieve() {
  error.value = ''
  kbResult.value = null
  try {
    kbResult.value = await api.retrieve(kbQuery.value)
  } catch (e) {
    error.value = e.message || String(e)
  }
}

async function doMemSearch() {
  error.value = ''
  memResult.value = null
  try {
    memResult.value = await api.memorySearch(memUserId.value, memQuery.value)
    const nodes = memResult.value?.raw?.memory_nodes
    if (Array.isArray(nodes) && nodes[0]?.memory_node_id) {
      lastNodeId.value = nodes[0].memory_node_id
    }
  } catch (e) {
    error.value = e.message || String(e)
  }
}

async function doMemAdd() {
  error.value = ''
  notice.value = ''
  try {
    await api.memoryAdd({
      user_id: memUserId.value,
      custom_content: memContent.value,
    })
    notice.value = '记忆已写入'
  } catch (e) {
    error.value = e.message || String(e)
  }
}

async function doMemDelete() {
  error.value = ''
  if (!lastNodeId.value) {
    error.value = '先检索拿到 memory_node_id'
    return
  }
  try {
    await api.memoryDelete(lastNodeId.value)
    notice.value = `已删除 ${lastNodeId.value}`
  } catch (e) {
    error.value = e.message || String(e)
  }
}

onMounted(() => {
  refreshDocs().catch((e) => {
    error.value = e.message || String(e)
  })
})
</script>

<template>
  <div class="layout">
    <aside class="side">
      <h1 class="brand">Vault</h1>
      <p>Anima 知识 / 记忆运营台</p>
      <nav class="nav">
        <button :class="{ active: tab === 'docs' }" @click="tab = 'docs'">知识库文档</button>
        <button :class="{ active: tab === 'kb' }" @click="tab = 'kb'">知识试检索</button>
        <button :class="{ active: tab === 'mem' }" @click="tab = 'mem'">用户记忆</button>
        <button :class="{ active: tab === 'memq' }" @click="tab = 'memq'">记忆试检索</button>
      </nav>
      <div class="panel" style="margin-top: 1rem; padding: 0.75rem">
        <label class="muted">X-Vault-Token</label>
        <input v-model="token" style="margin: 0.4rem 0" />
        <button class="primary" @click="saveToken">保存</button>
      </div>
    </aside>

    <main class="main">
      <p v-if="error" class="err">{{ error }}</p>
      <p v-if="notice" class="ok">{{ notice }}</p>

      <section v-show="tab === 'docs'" class="panel">
        <h2>知识库文档</h2>
        <div class="row">
          <input type="file" @change="(e) => (uploadFile = e.target.files?.[0] || null)" />
          <input v-model="uploadTitle" placeholder="标题（可选）" />
          <button class="primary" @click="doUpload">上传并导入</button>
          <button @click="refreshDocs">刷新</button>
        </div>
        <table>
          <thead>
            <tr>
              <th>ID</th>
              <th>标题</th>
              <th>状态</th>
              <th>fileId</th>
              <th>更新</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="d in docs" :key="d.id">
              <td>{{ d.id }}</td>
              <td>{{ d.title }}</td>
              <td>{{ d.status }}</td>
              <td class="muted">{{ d.bailianFileId }}</td>
              <td class="muted">{{ d.updatedAt }}</td>
            </tr>
          </tbody>
        </table>
        <p v-if="!docs.length" class="muted">暂无记录。先配置百炼 Key 再上传。</p>
      </section>

      <section v-show="tab === 'kb'" class="panel">
        <h2>知识试检索</h2>
        <div class="row">
          <input v-model="kbQuery" placeholder="查询文本" />
          <button class="primary" @click="doRetrieve">检索</button>
        </div>
        <pre v-if="kbResult">{{ JSON.stringify(kbResult, null, 2) }}</pre>
      </section>

      <section v-show="tab === 'mem'" class="panel">
        <h2>用户记忆补录</h2>
        <div class="row">
          <input v-model="memUserId" placeholder="userid（UUID，见 brain /api/auth/me）" />
        </div>
        <textarea v-model="memContent" placeholder="要写入的事实记忆内容" />
        <div class="row" style="margin-top: 0.75rem">
          <button class="primary" @click="doMemAdd">写入记忆</button>
        </div>
      </section>

      <section v-show="tab === 'memq'" class="panel">
        <h2>记忆试检索</h2>
        <div class="row">
          <input v-model="memUserId" placeholder="userid（UUID）" />
          <input v-model="memQuery" placeholder="查询" />
          <button class="primary" @click="doMemSearch">检索</button>
        </div>
        <div class="row">
          <input v-model="lastNodeId" placeholder="memory_node_id（可删）" />
          <button class="danger" @click="doMemDelete">删除节点</button>
        </div>
        <pre v-if="memResult">{{ JSON.stringify(memResult, null, 2) }}</pre>
      </section>
    </main>
  </div>
</template>
