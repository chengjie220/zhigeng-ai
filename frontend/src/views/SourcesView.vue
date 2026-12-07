<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import EmptyState from '@/components/EmptyState.vue'
import { createSource, deleteSource, getSources, probeSourceUrl, syncSource } from '@/api/sources'
import type { SourceItem, SourceProbeResult } from '@/types/notice'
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
const urlInput = ref('')
const probing = ref(false)
const probeResult = ref<SourceProbeResult | null>(null)
const formName = ref('')
const formUrl = ref('')
const submitting = ref(false)
/** 正在同步的来源 id，用于把卡片上的按钮切成「同步中…」 */
const syncingId = ref<number | null>(null)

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
  urlInput.value = ''
  probeResult.value = null
  formName.value = ''
  formUrl.value = ''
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
    // 加完立刻抓最近十几条：定时任务 6 小时才跑一轮，等不起
    ElMessage.info('已添加，正在采集该站点的通知…')
    syncingId.value = created.id
    try {
      const r = await syncSource(created.id, 12)
      if (r.error) ElMessage.warning(`已添加，但首次采集失败：${r.error}`)
      else ElMessage.success(`已采集 ${r.found ?? 0} 条，新增 ${r.added ?? 0} 条`)
    } catch {
      ElMessage.warning('已添加，首次采集超时，可点卡片上的「立即同步」重试')
    } finally {
      syncingId.value = null
    }
    await load()
  } catch (e) {
    const message = e instanceof Error ? e.message : '添加失败，请稍后重试'
    ElMessage.error(message)
  } finally {
    submitting.value = false
  }
}

/** 手动同步单个来源（定时任务之外的即时补采） */
async function onSync(s: SourceItem) {
  syncingId.value = s.id
  try {
    const r = await syncSource(s.id, 15)
    if (r.error) ElMessage.warning(`采集失败：${r.error}`)
    else ElMessage.success(`${s.name}：发现 ${r.found ?? 0} 条，新增 ${r.added ?? 0} 条`)
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '同步失败，请稍后重试')
  } finally {
    syncingId.value = null
  }
}

/** 超过这个小时数没同步，就认为该补一轮 */
const AUTO_SYNC_GAP_HOURS = 3
/** 页面级节流，避免每次刷新都触发抓取 */
const AUTO_SYNC_KEY = 'zhigeng_auto_sync_at'
let autoSyncing = false

async function autoCatchUp() {
  if (autoSyncing) return
  const targets = sources.value.filter((s) => {
    if (s.enabled === false) return false
    if (!s.last_synced_at) return true
    const t = new Date(s.last_synced_at.replace(' ', 'T')).getTime()
    return Number.isFinite(t) && Date.now() - t > AUTO_SYNC_GAP_HOURS * 3600 * 1000
  })
  if (!targets.length) return
  const last = Number(localStorage.getItem(AUTO_SYNC_KEY) || 0)
  if (Date.now() - last < 30 * 60 * 1000) return
  localStorage.setItem(AUTO_SYNC_KEY, String(Date.now()))
  autoSyncing = true
  try {
    // 只补最旧的两个，避免一次开页就长时间占用
    for (const s of targets.slice(0, 2)) {
      syncingId.value = s.id
      await syncSource(s.id, 8).catch(() => null)
    }
  } finally {
    syncingId.value = null
    autoSyncing = false
    await load()
  }
}

onMounted(async () => {
  await load()
  // 后台定时线程依赖服务常驻；容器休眠期间不会跑，所以打开页面时顺手补采一次
  void autoCatchUp()
})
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
      description="点击右上角「添加信息源」，粘贴校园网站的通知列表页地址"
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
            <div class="source-foot-actions">
              <span class="source-sync-at">
                {{ s.last_synced_at ? `上次同步 ${s.last_synced_at}` : '尚未同步' }}
              </span>
              <button
                type="button"
                class="link-sync"
                :disabled="syncingId === s.id"
                @click="onSync(s)"
              >
                {{ syncingId === s.id ? '同步中…' : '立即同步' }}
              </button>
              <button type="button" class="link-remove" @click="onRemove(s)">移除</button>
            </div>
          </div>
        </div>
      </div>
    </template>

    <el-dialog v-model="dialogVisible" title="添加信息源" width="640px" class="add-dialog">
      <p class="add-tip">
        粘贴校园网站的通知列表页（例如 <code>https://www.cdu.edu.cn/tzgg.htm</code>），
        先点「探测」确认能采到标题，再加进来。
      </p>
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
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 4px 12px;
  margin-top: 2px;
  min-width: 0;
}
/* 网址独占一行：动作区变长后不能再跟它抢同一行，否则会被挤成一条竖线 */
.source-foot .source-url {
  flex: 1 1 100%;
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
/* 上次同步时间 + 立即同步：定时任务 6 小时一轮，用户加完来源不想干等 */
.source-foot-actions {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-shrink: 0;
  flex-wrap: wrap;
  margin-left: auto;
}
.source-sync-at {
  font-size: 12px;
  color: var(--zg-text-secondary);
  opacity: 0.8;
  white-space: nowrap;
}
.link-sync {
  border: none;
  padding: 3px 8px;
  border-radius: 6px;
  background: none;
  color: #2f6f5e;
  font-size: 13px;
  cursor: pointer;
  opacity: 0.8;
  transition: opacity 0.15s ease, background 0.15s ease;
}
.link-sync:hover:not(:disabled) {
  opacity: 1;
  background: #e8f3ef;
}
.link-sync:disabled {
  cursor: default;
  opacity: 0.5;
}
.add-tip {
  margin: 0 0 12px;
  color: var(--zg-text-secondary);
  font-size: 13px;
  line-height: 1.7;
}
.add-tip code {
  padding: 1px 5px;
  border-radius: 4px;
  background: #f2f5f3;
  font-size: 12px;
  word-break: break-all;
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
