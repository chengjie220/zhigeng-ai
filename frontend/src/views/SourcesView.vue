<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import EmptyState from '@/components/EmptyState.vue'
import {
  addSourceArticles,
  checkWechatAccount,
  createSource,
  deleteSource,
  getSources,
  probeSourceUrl,
  resolveWechatArticle,
  searchSourceSites,
  suggestWechatAccounts,
  syncSource,
} from '@/api/sources'
import { checkWechatNow } from '@/api/push'
import type {
  SourceItem,
  SourceProbeResult,
  SourceSearchResult,
  WechatAccountCheckResult,
  WechatAccountSuggestion,
} from '@/types/notice'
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
/** 补录文章弹窗：微信不开放公众号历史列表，只能把推文链接贴进来 */
const linkDialog = ref(false)
const linkSource = ref<SourceItem | null>(null)
const linkText = ref('')
const linkSubmitting = ref(false)

/** 公众号订阅模式：只填公众号名 + 关键词 */
type AccountSuggestionOption = WechatAccountSuggestion & { value: string }
const accountName = ref('')
const accountKeywords = ref<string[]>(['竞赛', '公示'])
const customKeyword = ref('')
const accountSuggestions = ref<WechatAccountSuggestion[]>([])
const accountCheck = ref<WechatAccountCheckResult | null>(null)
const checkingAccount = ref(false)
const liveSearching = ref(false)
/** 粘贴链接识别出来的那篇文章：跟着订阅一起入库 */
const seedUrl = ref('')
const seedAccount = ref('')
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

function localMatches(query: string): AccountSuggestionOption[] {
  const q = query.trim().toLowerCase()
  return accountSuggestions.value
    .filter(
      (s) =>
        !q || s.name.toLowerCase().includes(q) || (s.category || '').toLowerCase().includes(q),
    )
    .map((s) => ({ ...s, value: s.name }))
}

/** 输入即联网：先给本地已核实候选，再异步补上实时检索结果 */
let liveSeq = 0
function queryAccountSuggestions(query: string, cb: (items: AccountSuggestionOption[]) => void) {
  const local = localMatches(query)
  cb(local)
  const q = query.trim()
  if (q.length < 2 || /^https?:\/\//i.test(q)) {
    liveSearching.value = false
    return
  }
  void runLiveSuggest(q, cb, local)
}

async function runLiveSuggest(
  q: string,
  cb: (items: AccountSuggestionOption[]) => void,
  local: AccountSuggestionOption[],
) {
  const seq = ++liveSeq
  liveSearching.value = true
  try {
    const result = await suggestWechatAccounts(q, true)
    if (seq !== liveSeq) return
    const seen = new Set<string>()
    const merged: AccountSuggestionOption[] = []
    for (const item of result) {
      const key = item.name.toLowerCase()
      if (seen.has(key)) continue
      seen.add(key)
      merged.push({ ...item, value: item.name })
    }
    // 本地候选可能比检索结果更全（例如已订阅但没被检索到），补在后面
    for (const item of local) {
      const key = item.name.toLowerCase()
      if (seen.has(key)) continue
      seen.add(key)
      merged.push(item)
    }
    cb(merged)
  } catch {
    // 联网检索失败时保留本地候选，不打断输入
  } finally {
    if (seq === liveSeq) liveSearching.value = false
  }
}

let resolvingUrl = ''
async function onAccountInput(value: string) {
  accountCheck.value = null
  const text = (value || '').trim()
  // 直接粘贴该号任意一篇推文链接：抓页面读真实账号名，不依赖搜索引擎
  if (!/^https?:\/\//i.test(text) || !text.includes('mp.weixin.qq.com')) return
  if (text === resolvingUrl) return
  resolvingUrl = text
  try {
    const result = await resolveWechatArticle(text)
    if (accountName.value.trim() !== text) return
    if (result.ok && result.account) {
      accountName.value = result.account
      seedUrl.value = text
      seedAccount.value = result.account
      accountCheck.value = {
        name: result.account,
        exists: true,
        matched: result.account,
        source: '文章链接',
        reason: '',
      }
    } else if (result.reason) {
      resolvingUrl = ''
      ElMessage.warning(result.reason)
    }
  } catch {
    resolvingUrl = ''
    ElMessage.warning('文章读取失败，请检查链接')
  }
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
        source: item.source === 'live' ? '实时检索' : '目录',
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
  seedUrl.value = ''
  seedAccount.value = ''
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
    const seed =
      isAccount && seedAccount.value && seedAccount.value === accountName.value.trim()
        ? seedUrl.value
        : ''
    const created = await createSource({
      name: isAccount ? accountName.value.trim() : formName.value.trim(),
      url: isAccount ? accountLink.value : formUrl.value.trim(),
      content_types: isAccount ? '公众号' : '自定义来源',
      account_name: isAccount ? accountName.value.trim() : '',
      keywords,
      monitor: true,
      verified: isAccount,
      seed_url: seed,
    })
    sources.value = [...sources.value, created]
    // 存过订阅清单的用户要让新来源进清单，否则首页整站把它过滤掉
    addSourceToSubscription(created.id)
    subscribedMap.value = { ...subscribedMap.value, [created.id]: true }
    dialogVisible.value = false
    ElMessage.success(isAccount ? '已订阅并开始监控，正在同步文章' : '已添加信息源')
    if (isAccount) {
      void loadAccountSuggestions()
      // 后台立刻拉一次，不用等 5 分钟一轮的定时复查
      void syncSource(created.id)
        .then(() => load())
        .catch(() => undefined)
    }
  } catch (e) {
    const message = e instanceof Error ? e.message : '添加失败，请稍后重试'
    ElMessage.error(message)
  } finally {
    submitting.value = false
  }
}

function openLinkDialog(s: SourceItem) {
  linkSource.value = s
  linkText.value = ''
  linkDialog.value = true
}

/** 从整段粘贴文本里挑出公众号文章链接，一行一个也认 */
function parseArticleLinks(text: string): string[] {
  const found = (text || '').match(/https?:\/\/mp\.weixin\.qq\.com\/s[^\s"'<>]*/g) ?? []
  const cleaned = found.map((u) => u.replace(/[)）,.。,;；]+$/, ''))
  return [...new Set(cleaned)]
}

async function submitLinks() {
  if (!linkSource.value) return
  const urls = parseArticleLinks(linkText.value)
  if (!urls.length) {
    ElMessage.warning('没识别到公众号文章链接，请粘贴 mp.weixin.qq.com/s/... 形式的地址')
    return
  }
  linkSubmitting.value = true
  try {
    const result = await addSourceArticles(linkSource.value.id, urls)
    linkDialog.value = false
    ElMessage.success(`已收录 ${result.queued} 篇，新增 ${result.added} 条通知`)
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '导入失败，请稍后重试')
  } finally {
    linkSubmitting.value = false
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
          <div class="source-types">
            {{ s.content_types }}
            <span class="source-count">{{ s.notice_count || 0 }} 条通知</span>
          </div>
          <div class="source-foot">
            <button
              v-if="s.url.startsWith('wechat-account://')"
              type="button"
              class="link-add"
              @click="openLinkDialog(s)"
            >
              + 补录文章
            </button>
            <a
              v-else
              class="source-url"
              :href="s.url"
              target="_blank"
              rel="noopener"
            >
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
            :debounce="400"
            placeholder="输入公众号名称，边打边联网搜索"
            clearable
            @select="onAccountSelect"
            @input="onAccountInput"
          >
            <template #default="{ item }">
              <div class="suggest-row">
                <span class="suggest-name">{{ item.value }}</span>
                <span v-if="item.category" class="suggest-category">{{ item.category }}</span>
              </div>
              <div v-if="item.source === 'live' && item.hint" class="suggest-hint">
                {{ item.hint }}
              </div>
            </template>
            <template #append>
              <el-button :loading="checkingAccount" @click="verifyAccount">验证</el-button>
            </template>
          </el-autocomplete>
          <div v-if="liveSearching" class="live-tip">正在联网检索公众号…</div>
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

    <el-dialog v-model="linkDialog" title="补录文章" width="560px">
      <p class="link-tip">
        微信不开放公众号历史列表，自动发现只能捞到零星几篇。把要监控的推文链接粘进来，一行一个即可。
      </p>
      <el-input
        v-model="linkText"
        type="textarea"
        :rows="6"
        placeholder="https://mp.weixin.qq.com/s/..."
      />
      <template #footer>
        <el-button @click="linkDialog = false">取消</el-button>
        <el-button type="primary" :loading="linkSubmitting" @click="submitLinks">导入并同步</el-button>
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
.suggest-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.suggest-name {
  font-size: 14px;
}
.suggest-category {
  flex: none;
  font-size: 12px;
  color: var(--zg-text-secondary);
}
.suggest-hint {
  overflow: hidden;
  font-size: 12px;
  color: var(--zg-text-secondary);
  text-overflow: ellipsis;
  white-space: nowrap;
}
.live-tip {
  margin-top: 6px;
  font-size: 12.5px;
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
.source-count {
  margin-left: 8px;
  padding: 1px 7px;
  border-radius: 9px;
  background: var(--zg-fill, #f2f4f3);
  color: var(--zg-text-secondary);
  font-size: 12px;
  white-space: nowrap;
}
/* 卡片底部操作行：左边原文/补录，右边移除，URL 过长时省略 */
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
/* 公众号卡片上的补录入口：长得像链接，不抢主操作 */
.link-add {
  flex: none;
  padding: 0;
  border: 0;
  background: none;
  color: var(--zg-primary, #2f7d5d);
  font-size: 13px;
  cursor: pointer;
}
.link-add:hover {
  text-decoration: underline;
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
.link-tip {
  margin: 0 0 10px;
  color: var(--zg-text-secondary);
  font-size: 13px;
  line-height: 1.6;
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
