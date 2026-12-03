<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import EmptyState from '@/components/EmptyState.vue'
import {
  checkWechatAccount,
  createSource,
  getSources,
  probeSourceUrl,
  searchSourceSites,
  suggestWechatAccounts,
} from '@/api/sources'
import { checkWechatNow } from '@/api/push'
import type {
  SourceItem,
  SourceProbeResult,
  SourceSearchResult,
  WechatAccountCheckResult,
  WechatAccountSuggestion,
} from '@/types/notice'
import { getSelectedSourceIds, isSourceSubscribed, toggleSourceId } from '@/utils/sourcePrefs'

const loading = ref(true)
const error = ref('')
const sources = ref<SourceItem[]>([])
/** 订阅状态映射，驱动开关显示 */
const subscribedMap = ref<Record<number, boolean>>({})

/** 添加信息源弹窗 */
const dialogVisible = ref(false)
const activeTab = ref<'search' | 'url' | 'wechat'>('search')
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

/** 公众号订阅模式：只填公众号名 + 关键词 */
type AccountSuggestionOption = WechatAccountSuggestion & { value: string }
const accountName = ref('')
const accountKeywords = ref<string[]>(['竞赛', '公示'])
const customKeyword = ref('')
const accountSuggestions = ref<WechatAccountSuggestion[]>([])
const accountCheck = ref<WechatAccountCheckResult | null>(null)
const checkingAccount = ref(false)
const WECHAT_KEYWORDS = ['竞赛', '公示', '考试', '招聘', '活动', '讲座']
const accountLink = computed(() => `wechat-account://${accountName.value.trim()}`)
const checkingNow = ref(false)

async function load() {
  loading.value = true
  error.value = ''
  try {
    sources.value = await getSources()
    const map: Record<number, boolean> = {}
    for (const s of sources.value) map[s.id] = isSourceSubscribed(s.id)
    subscribedMap.value = map
  } catch {
    error.value = '信息源加载失败，请稍后重试'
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

function effectiveKeywords(): string[] {
  const extra = customKeyword.value
    .split(/[,，、]/)
    .map((s) => s.trim())
    .filter(Boolean)
  return [...new Set([...accountKeywords.value, ...extra])]
}

async function loadAccountSuggestions() {
  try {
    accountSuggestions.value = await suggestWechatAccounts()
  } catch {
    accountSuggestions.value = []
  }
}

function queryAccountSuggestions(query: string, cb: (items: AccountSuggestionOption[]) => void) {
  const q = query.trim().toLowerCase()
  const items = accountSuggestions.value
    .filter((s) => !q || s.name.toLowerCase().includes(q))
    .map((s) => ({ ...s, value: s.name }))
  cb(items)
}

function onAccountInput() {
  accountCheck.value = null
}

function onAccountSelect(item: AccountSuggestionOption) {
  accountName.value = item.name
  if (item.subscribed) {
    ElMessage.warning('这个公众号已经在信息源列表中')
  }
  accountCheck.value = item.verified
    ? {
        name: item.name,
        exists: true,
        matched: item.name,
        source: '推荐',
        reason: '',
      }
    : null
}

async function verifyAccount(): Promise<boolean> {
  const name = accountName.value.trim()
  if (!name) {
    ElMessage.warning('请先填写公众号名称')
    return false
  }
  checkingAccount.value = true
  try {
    const result = await checkWechatAccount(name)
    accountCheck.value = result
    if (!result.exists) ElMessage.error(result.reason || '未找到这个公众号')
    return result.exists
  } catch {
    accountCheck.value = {
      name,
      exists: false,
      matched: '',
      source: '',
      reason: '校验失败，请稍后重试',
    }
    ElMessage.warning('校验失败，请稍后重试')
    return false
  } finally {
    checkingAccount.value = false
  }
}

async function runCheckNow() {
  checkingNow.value = true
  try {
    const result = await checkWechatNow()
    await load()
    ElMessage.success(result.new ? `发现 ${result.new} 条新推文` : '已检查，暂无新推文')
  } catch {
    ElMessage.warning('检查失败，请稍后重试')
  } finally {
    checkingNow.value = false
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
  accountName.value = ''
  accountKeywords.value = ['竞赛', '公示']
  customKeyword.value = ''
  accountCheck.value = null
  void loadAccountSuggestions()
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
  const isAccount = activeTab.value === 'wechat'
  if (isAccount && !accountName.value.trim()) {
    ElMessage.warning('请填写公众号名称')
    return
  }
  if (
    isAccount &&
    (!accountCheck.value?.exists || accountCheck.value.name !== accountName.value.trim())
  ) {
    const ok = await verifyAccount()
    if (!ok) return
  }
  if (!isAccount && (!formName.value.trim() || !formUrl.value.trim())) {
    ElMessage.warning('请填写信息源名称和网址')
    return
  }
  submitting.value = true
  try {
    const keywords = isAccount ? effectiveKeywords() : []
    const created = await createSource({
      name: isAccount ? accountName.value.trim() : formName.value.trim(),
      url: isAccount ? accountLink.value : formUrl.value.trim(),
      content_types: isAccount ? '公众号' : '自定义来源',
      account_name: isAccount ? accountName.value.trim() : '',
      keywords,
      monitor: true,
      verified: isAccount,
    })
    sources.value = [...sources.value, created]
    subscribedMap.value = { ...subscribedMap.value, [created.id]: true }
    dialogVisible.value = false
    ElMessage.success(isAccount ? '已订阅公众号' : '已添加信息源')
    if (isAccount) void loadAccountSuggestions()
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
        <el-button :loading="checkingNow" @click="runCheckNow">检查公众号更新</el-button>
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
          <div class="source-types">{{ s.content_types }}</div>
          <a
            v-if="!s.url.startsWith('wechat-account://')"
            class="source-url"
            :href="s.url"
            target="_blank"
            rel="noopener"
          >
            {{ s.url }} ↗
          </a>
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
            没有找到候选站点。切换到「粘贴网址」直接添加。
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

        <el-tab-pane label="公众号订阅" name="wechat">
          <el-autocomplete
            v-model="accountName"
            class="account-input"
            :fetch-suggestions="queryAccountSuggestions"
            placeholder="输入公众号名称，或从推荐中选择"
            clearable
            @select="onAccountSelect"
            @input="onAccountInput"
          >
            <template #default="{ item }">
              <span class="suggest-name">{{ item.value }}</span>
              <span v-if="item.category" class="suggest-category">{{ item.category }}</span>
            </template>
            <template #append>
              <el-button :loading="checkingAccount" @click="verifyAccount">验证</el-button>
            </template>
          </el-autocomplete>
          <div
            v-if="accountCheck"
            class="account-check"
            :class="{ bad: !accountCheck.exists }"
          >
            <template v-if="accountCheck.exists">✓ 已确认：{{ accountCheck.matched || accountCheck.name }}</template>
            <template v-else>{{ accountCheck.reason || '未找到这个公众号' }}</template>
          </div>
          <div class="keyword-block">
            <span class="keyword-label">关键词</span>
            <el-checkbox-group v-model="accountKeywords">
              <el-checkbox v-for="kw in WECHAT_KEYWORDS" :key="kw" :value="kw" :label="kw" />
            </el-checkbox-group>
            <el-input
              v-model="customKeyword"
              class="keyword-custom"
              placeholder="其他关键词，逗号分隔"
            />
          </div>
        </el-tab-pane>
      </el-tabs>

      <div v-if="activeTab !== 'wechat'" class="add-form">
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
.account-input {
  width: 100%;
}
.suggest-name {
  font-size: 14px;
}
.suggest-category {
  float: right;
  font-size: 12px;
  color: var(--zg-text-secondary);
}
.account-check {
  margin-top: 8px;
  font-size: 13px;
  color: #2f8f5b;
}
.account-check.bad {
  color: #c45656;
}
.keyword-block {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-top: 14px;
}
.keyword-label {
  font-size: 13px;
  color: var(--zg-text-secondary);
}
.keyword-custom {
  max-width: 320px;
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
.source-url {
  font-size: 13px;
  word-break: break-all;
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
