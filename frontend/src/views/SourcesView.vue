<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import EmptyState from '@/components/EmptyState.vue'
import {
  createSource,
  deleteSource,
  getSources,
  probeSourceUrl,
  searchSourceSites,
} from '@/api/sources'
import type { SourceItem, SourceProbeResult, SourceSearchResult } from '@/types/notice'
import {
  addSourceToSubscription,
  getSelectedSourceIds,
  isSourceSubscribed,
  removeSourceFromSubscription,
  toggleSourceId,
} from '@/utils/sourcePrefs'

const loading = ref(true)
const error = ref('')
const sources = ref<SourceItem[]>([])
/** 订阅状态映射，驱动开关显示 */
const subscribedMap = ref<Record<number, boolean>>({})

/** 添加信息源弹窗 */
const dialogVisible = ref(false)
const activeTab = ref<'search' | 'url'>('search')
const keyword = ref('')
const searchResults = ref<SourceSearchResult[]>([])
const searching = ref(false)
const searched = ref(false)
const urlInput = ref('')
const probing = ref(false)
const probeResult = ref<SourceProbeResult | null>(null)
const formName = ref('')
const formUrl = ref('')
const submitting = ref(false)

async function load() {
  loading.value = true
  error.value = ''
  try {
    sources.value = await getSources()
    const map: Record<number, boolean> = {}
    for (const s of sources.value) map[s.id] = isSourceSubscribed(s.id)
    subscribedMap.value = map
  } catch {
    error.value = '无法连接后端接口，请确认服务已启动'
  } finally {
    loading.value = false
  }
}

function onToggle(id: number, val: boolean) {
  // 传入全部来源 ID：首次操作时才能正确地把「全部订阅」展开成显式列表
  const nowOn = toggleSourceId(
    id,
    sources.value.map((s) => s.id),
  )
  subscribedMap.value = { ...subscribedMap.value, [id]: nowOn }
  const ids = getSelectedSourceIds()
  ElMessage.success(nowOn ? '已订阅，首页将展示该来源' : '已取消订阅')
  if (ids && ids.length === 0) {
    ElMessage.warning('已取消全部订阅，首页将没有内容可展示')
  }
  void val
}

/**
 * 移除信息源。后端会把该来源已采集的通知一并删除，
 * 所以确认框里必须把条数写清楚，不能让用户以为只是从列表里藏起来。
 */
async function onRemove(s: SourceItem) {
  const count = s.notice_count || 0
  const detail = count
    ? `「${s.name}」及其 ${count} 条通知会被删除，删除后无法恢复。`
    : `「${s.name}」会被删除，删除后无法恢复。`
  try {
    await ElMessageBox.confirm(detail, '移除信息源', {
      type: 'warning',
      confirmButtonText: '确认移除',
      cancelButtonText: '取消',
      confirmButtonClass: 'el-button--danger',
    })
  } catch {
    return
  }
  try {
    const result = await deleteSource(s.id)
    removeSourceFromSubscription(s.id)
    await load()
    ElMessage.success(
      result.notices
        ? `已移除「${result.name}」，同时删除 ${result.notices} 条通知`
        : `已移除「${result.name}」`,
    )
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '移除失败，请稍后重试')
  }
}

function openAdd() {
  dialogVisible.value = true
  activeTab.value = 'search'
  keyword.value = ''
  searchResults.value = []
  searched.value = false
  urlInput.value = ''
  probeResult.value = null
  formName.value = ''
  formUrl.value = ''
}

async function runSearch() {
  if (!keyword.value.trim()) return
  searching.value = true
  searched.value = true
  try {
    searchResults.value = await searchSourceSites(keyword.value)
    if (!searchResults.value.length) ElMessage.info('没有搜到匹配站点，试试直接粘贴网址')
  } catch {
    searchResults.value = []
    ElMessage.warning('联网搜索暂时不可用，可以直接粘贴网址添加')
  } finally {
    searching.value = false
  }
}

function chooseResult(item: SourceSearchResult) {
  formUrl.value = item.url
  formName.value = item.title
  urlInput.value = item.url
  void runProbe(item.url)
}

async function runProbe(url = urlInput.value) {
  if (!url.trim()) {
    ElMessage.warning('请先填写网址')
    return
  }
  probing.value = true
  try {
    const result = await probeSourceUrl(url.trim())
    probeResult.value = result
    formUrl.value = url.trim()
    if (!formName.value) formName.value = result.name
  } catch {
    ElMessage.warning('探测失败，仍可尝试添加后再同步验证')
  } finally {
    probing.value = false
  }
}

async function submitAdd() {
  if (!formName.value.trim() || !formUrl.value.trim()) {
    ElMessage.warning('请填写信息源名称和网址')
    return
  }
  submitting.value = true
  try {
    const created = await createSource({
      name: formName.value.trim(),
      url: formUrl.value.trim(),
      content_types: '自定义来源',
    })
    sources.value = [...sources.value, created]
    // 存过订阅清单的用户要让新来源进清单，否则首页整站把它过滤掉
    addSourceToSubscription(created.id)
    subscribedMap.value = { ...subscribedMap.value, [created.id]: true }
    dialogVisible.value = false
    ElMessage.success('已添加信息源')
  } catch (e) {
    const message = e instanceof Error ? e.message : '添加失败，请稍后重试'
    ElMessage.error(message)
  } finally {
    submitting.value = false
  }
}

onMounted(load)
</script>

<template>
  <div class="zg-container sources-page">
    <div class="page-head source-page-head">
      <h1>信息源管理</h1>
      <div class="head-actions">
        <el-button type="primary" @click="openAdd">+ 添加信息源</el-button>
      </div>
    </div>

    <div v-if="loading" class="source-grid">
      <div v-for="i in 3" :key="i" class="zg-card source-card">
        <el-skeleton animated>
          <template #template>
            <el-skeleton-item variant="text" style="width: 50%; height: 22px" />
            <el-skeleton-item variant="text" style="width: 90%; height: 16px" />
            <el-skeleton-item variant="text" style="width: 60%; height: 16px" />
          </template>
        </el-skeleton>
      </div>
    </div>

    <EmptyState v-else-if="error" title="信息源加载失败" :description="error">
      <el-button type="primary" @click="load">重新加载</el-button>
    </EmptyState>

    <EmptyState
      v-else-if="sources.length === 0"
      title="暂无信息源"
      description="点击右上角「添加信息源」搜索或粘贴一个网站"
    />

    <template v-else>
      <div class="source-grid">
        <div v-for="s in sources" :key="s.id" class="zg-card source-card">
          <div class="source-head">
            <div class="source-name">
              {{ s.name }}
              <el-tag v-if="s.is_custom" size="small" type="success" effect="plain">自定义</el-tag>
            </div>
            <div class="source-toggle">
              <span class="toggle-label">{{ subscribedMap[s.id] ? '已订阅' : '未订阅' }}</span>
              <el-switch
                :model-value="subscribedMap[s.id] ?? false"
                @change="(val: string | number | boolean) => onToggle(s.id, Boolean(val))"
              />
            </div>
          </div>
          <div class="source-types">
            {{ s.content_types }}
            <span class="source-count">{{ s.notice_count || 0 }} 条通知</span>
          </div>
          <div class="source-foot">
            <a class="source-url" :href="s.url" target="_blank" rel="noopener">
              {{ s.url }} ↗
            </a>
            <button type="button" class="link-remove" @click="onRemove(s)">移除</button>
          </div>
        </div>
      </div>
    </template>

    <el-dialog v-model="dialogVisible" title="添加信息源" width="720px" class="add-dialog">
      <el-tabs v-model="activeTab">
        <el-tab-pane label="关键词搜索" name="search">
          <el-input
            v-model="keyword"
            placeholder="例如：成都大学 教务处 通知、奖学金公示、就业信息"
            clearable
            @keyup.enter="runSearch"
          >
            <template #append>
              <el-button :loading="searching" @click="runSearch">搜索网站</el-button>
            </template>
          </el-input>

          <div v-if="searching" class="result-list">
            <el-skeleton v-for="i in 3" :key="i" :rows="2" animated class="result-skeleton" />
          </div>
          <div v-else-if="searched && !searchResults.length" class="dialog-empty">
            没搜到可用的校园站点（搜索引擎常忽略 site: 限制，返回的多是百科和攻略，已被过滤）。
            切换到「粘贴网址」直接添加更可靠；输入「成都大学」可直接选已收录的校内栏目。
          </div>
          <div v-else class="result-list">
            <button
              v-for="item in searchResults"
              :key="item.url"
              type="button"
              class="result-item"
              :class="{ selected: formUrl === item.url }"
              @click="chooseResult(item)"
            >
              <span class="result-title">{{ item.title }}</span>
              <span class="result-url">{{ item.domain }}</span>
              <span class="result-snippet">{{ item.snippet }}</span>
            </button>
          </div>
        </el-tab-pane>

        <el-tab-pane label="粘贴网址" name="url">
          <el-input v-model="urlInput" placeholder="https://example.edu.cn/index/tzgg.htm" clearable>
            <template #append>
              <el-button :loading="probing" @click="runProbe()">探测网址</el-button>
            </template>
          </el-input>
          <div v-if="probeResult" class="probe-panel" :class="{ bad: !probeResult.ok }">
            <strong>{{ probeResult.ok ? '可以采集' : '需要确认' }}</strong>
            <p>{{ probeResult.reason }}</p>
            <ul v-if="probeResult.samples.length">
              <li v-for="(sample, i) in probeResult.samples" :key="i">{{ sample }}</li>
            </ul>
          </div>
        </el-tab-pane>
      </el-tabs>

      <div class="add-form">
        <div class="form-row">
          <label>信息源名称</label>
          <el-input v-model="formName" placeholder="例如：教务处 · 通知公告" />
        </div>
        <div class="form-row">
          <label>网址</label>
          <el-input v-model="formUrl" placeholder="https://..." />
        </div>
      </div>

      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="submitting" @click="submitAdd">确认添加</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.sources-page {
  padding-bottom: 40px;
}
.source-page-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
.head-actions {
  display: flex;
  gap: 8px;
  align-items: center;
}
.source-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(300px, 1fr));
  gap: 16px;
  margin-bottom: 18px;
}
.source-card {
  padding: 20px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.source-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 12px;
}
.source-name {
  font-size: 16px;
  font-weight: 700;
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.source-toggle {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-shrink: 0;
}
.toggle-label {
  font-size: 12.5px;
  color: var(--zg-text-secondary);
}
.source-types {
  color: var(--zg-text-secondary);
  font-size: 13px;
}
.source-count {
  margin-left: 8px;
  padding: 1px 7px;
  border-radius: 9px;
  background: var(--zg-fill, #f2f4f3);
  color: var(--zg-text-secondary);
  font-size: 12px;
  white-space: nowrap;
}
/* 卡片底部操作行：左边原文链接，右边移除，URL 过长时省略 */
.source-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-top: 2px;
  min-width: 0;
}
.source-foot .source-url {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.source-url {
  font-size: 13px;
  word-break: break-all;
}
/* 移除入口：默认淡红，悬停加重，避免和主操作抢视线 */
.link-remove {
  flex: none;
  margin-left: auto;
  padding: 2px 8px;
  border: 0;
  border-radius: 6px;
  background: none;
  color: #b45b5b;
  font-size: 13px;
  cursor: pointer;
  opacity: 0.75;
  transition: opacity 0.15s ease, background 0.15s ease;
}
.link-remove:hover {
  opacity: 1;
  background: #fdeeee;
}
.result-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-top: 12px;
  max-height: 240px;
  overflow-y: auto;
}
.result-item {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 2px;
  padding: 10px 12px;
  border: 1px solid var(--zg-border);
  border-radius: 8px;
  background: #fff;
  text-align: left;
  cursor: pointer;
  font: inherit;
  color: var(--zg-text);
}
.result-item:hover,
.result-item.selected {
  border-color: var(--zg-primary);
  background: var(--zg-primary-light);
}
.result-title {
  font-size: 14px;
  font-weight: 600;
}
.result-url {
  font-size: 12px;
  color: var(--zg-primary);
}
.result-snippet {
  font-size: 12px;
  color: var(--zg-text-secondary);
  line-height: 1.5;
}
.dialog-empty {
  padding: 20px;
  text-align: center;
  color: var(--zg-text-secondary);
  font-size: 13px;
}
.probe-panel {
  margin-top: 12px;
  padding: 12px 14px;
  border-radius: 8px;
  background: var(--zg-primary-light);
  color: var(--zg-primary);
}
.probe-panel.bad {
  background: #fff7e8;
  color: #8a5a12;
}
.probe-panel p {
  margin: 4px 0 0;
  font-size: 13px;
}
.probe-panel ul {
  margin: 8px 0 0;
  padding-left: 18px;
  font-size: 12px;
}
.add-form {
  display: flex;
  flex-direction: column;
  gap: 10px;
  margin-top: 18px;
  padding-top: 16px;
  border-top: 1px solid var(--zg-border);
}
.form-row {
  display: flex;
  align-items: center;
  gap: 12px;
}
.form-row label {
  flex: 0 0 90px;
  font-size: 13px;
  color: var(--zg-text-secondary);
}
.result-skeleton {
  padding: 8px;
}
@media (max-width: 720px) {
  .source-page-head {
    align-items: flex-start;
  }
  .source-grid {
    grid-template-columns: 1fr;
  }
  .form-row {
    flex-direction: column;
    align-items: stretch;
    gap: 4px;
  }
}
</style>
