<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage } from 'element-plus'
import DeadlineBadge from '@/components/DeadlineBadge.vue'
import EmptyState from '@/components/EmptyState.vue'
import { getAttachmentText, getNoticeDetail, USE_MOCK } from '@/api/notices'
import type { NoticeDetail } from '@/types/notice'
import { formatDateFull } from '@/utils/date'
import { getFavoriteIds, toggleFavorite as toggleFavStore } from '@/utils/favorites'
import { containsText, splitByKeyword } from '@/utils/highlight'
import { useTodos } from '@/composables/useTodos'
import { toISODate } from '@/utils/weekGrid'

const route = useRoute()
const loading = ref(true)
const loadError = ref('')
const notFound = ref(false)
const detail = ref<NoticeDetail | null>(null)
const favorited = ref(false)

/** 正文是否展开、是否发生实际溢出、当前高亮的证据原文 */
const bodyExpanded = ref(false)
const bodyOverflow = ref(false)
const bodyEl = ref<HTMLElement | null>(null)
const activeEvidence = ref('')

/** 与 .body-text.collapsed 的 max-height 保持一致 */
const BODY_CLAMP_PX = 240

/** 附件就地读取状态 */
const openAttachmentIndex = ref<number | null>(null)
const attachmentText = ref('')
const attachmentUnsupported = ref('')
const attachmentLoading = ref(false)

/** 正文按空行切成段落，再把当前高亮词切出来 */
const bodyParagraphs = computed(() => {
  const text = detail.value?.body_text?.trim() ?? ''
  if (!text) return []
  return text
    .split(/\n+/)
    .map((p) => p.trim())
    .filter(Boolean)
    .map((p) => splitByKeyword(p, activeEvidence.value))
})

const bodyCollapsed = computed(() => bodyOverflow.value && !bodyExpanded.value)

/**
 * 按真实渲染高度判断正文是否需要折叠。
 * 用字数阈值会让「字数多但排版后没超屏」的正文也显示「展开全文」，点击却没反应。
 */
async function measureBodyOverflow() {
  await nextTick()
  const el = bodyEl.value
  if (!el) {
    bodyOverflow.value = false
    return
  }
  bodyOverflow.value = el.scrollHeight > BODY_CLAMP_PX + 4
}

/** 展开/收起附件内容：能解析的直接读出来，不能解析的说明原因并保留原文件入口 */
async function toggleAttachment(index: number) {
  if (openAttachmentIndex.value === index) {
    openAttachmentIndex.value = null
    return
  }
  const attachment = detail.value?.attachments?.[index]
  if (!attachment) return
  openAttachmentIndex.value = index
  attachmentText.value = ''
  attachmentUnsupported.value = ''
  if (attachment.content) {
    attachmentText.value = attachment.content
    return
  }
  if (attachment.unsupported) {
    attachmentUnsupported.value = attachment.unsupported
    return
  }
  if (USE_MOCK) {
    attachmentUnsupported.value = '示例数据未附带该文件内容，请打开原文件查看'
    return
  }
  attachmentLoading.value = true
  try {
    const result = await getAttachmentText(detail.value!.id, index)
    attachmentText.value = result.content ?? ''
    attachmentUnsupported.value = result.unsupported ?? ''
  } catch {
    attachmentUnsupported.value = '暂时无法读取该文件内容，请打开原文件查看'
  } finally {
    attachmentLoading.value = false
  }
}

/** 切换到另一条通知时重置展开状态并按新正文重新测量 */
watch(
  () => detail.value?.id,
  () => {
    bodyExpanded.value = false
    bodyOverflow.value = false
    openAttachmentIndex.value = null
    attachmentText.value = ''
    attachmentUnsupported.value = ''
    measureBodyOverflow()
  },
)

/** 高亮只会改变正文内容渲染，不应把用户手动展开的正文重新折叠 */
watch(activeEvidence, () => {
  measureBodyOverflow()
})

/** 点击「在正文中定位」：命中则展开并滚动到正文，未命中则提示去原文核对 */
function locateEvidence(text: string) {
  if (!detail.value) return
  if (!containsText(detail.value.body_text, text)) {
    ElMessage.info('这段依据不在已采集的正文中，请点击「查看原文」核对')
    return
  }
  activeEvidence.value = activeEvidence.value === text ? '' : text
  bodyExpanded.value = true
  nextTick(() => {
    document.getElementById('notice-body')?.scrollIntoView({ behavior: 'smooth', block: 'center' })
  })
}

/** 原文证据字段中文名 */
const evidenceLabels: Record<string, string> = {
  deadline_date: '报名截止',
  deadline_time: '截止时间',
  application_method: '报名方式',
  audience: '参与对象',
  requirements: '报名要求',
  summary: '摘要',
}

const aiStatusLabel = computed(() => {
  if (!detail.value) return ''
  switch (detail.value.ai_status) {
    case 'done':
      return '已解析'
    case 'pending':
      return '信息整理中'
    default:
      return '解析失败'
  }
})

const aiStatusType = computed(() => {
  if (!detail.value) return 'info'
  switch (detail.value.ai_status) {
    case 'done':
      return 'success'
    case 'pending':
      return 'info'
    default:
      return 'danger'
  }
})

async function load() {
  const id = Number(route.params.id)
  if (!Number.isInteger(id) || id <= 0) {
    notFound.value = true
    loading.value = false
    return
  }
  loading.value = true
  loadError.value = ''
  notFound.value = false
  try {
    detail.value = await getNoticeDetail(id)
    favorited.value = getFavoriteIds().includes(id)
    // 切换通知时重置正文展开与高亮状态
    bodyExpanded.value = false
    activeEvidence.value = ''
    openAttachmentIndex.value = null
    attachmentText.value = ''
    attachmentUnsupported.value = ''
    // 从简报「看依据」跳转过来时，详情是异步渲染的，需在数据到位后再定位一次
    if (route.hash === '#evidence') {
      await nextTick()
      document.getElementById('evidence')?.scrollIntoView({ behavior: 'smooth', block: 'start' })
    }
  } catch (e) {
    if (e instanceof Error && e.message === 'NOT_FOUND') {
      notFound.value = true
    } else {
      loadError.value = '详情加载失败，请检查网络后重试'
    }
  } finally {
    loading.value = false
  }
}

function onToggleFavorite() {
  if (!detail.value) return
  toggleFavStore(detail.value.id)
  favorited.value = getFavoriteIds().includes(detail.value.id)
  ElMessage.success(favorited.value ? '已加入收藏' : '已取消收藏')
}

// ---------------- 加入我的待办 ----------------

const { todos, add } = useTodos()

/** 这条通知已经加过待办就不再重复加 */
const todoOfNotice = computed(() => {
  const id = detail.value?.id
  if (!id) return null
  return todos.value.find((t) => t.noticeId === id) ?? null
})

function onAddTodo() {
  const d = detail.value
  if (!d) return
  const today = toISODate(new Date())
  // 原文没写截止日期时不猜一个未来日期，落在今天并说明
  const date = d.deadline_date || today
  add({
    title: d.title,
    date,
    time: d.deadline_time,
    note: d.application_method ? `报名方式：${d.application_method}` : '',
    remind: 'same-day',
    remindAt: null,
    noticeId: d.id,
  })
  ElMessage.success(
    d.deadline_date
      ? '已加入待办，可在「本周日历」里修改提醒'
      : '原文没写截止日期，先按今天记下，可在日历里改',
  )
}

/** 字段值为空时统一显示「待核实」 */
function orPending(value: string | null | undefined): string {
  return value && value.trim() ? value : '待核实'
}

function joinOrPending(arr: string[] | undefined): string {
  return arr && arr.length ? arr.join('、') : '待核实'
}

/** 原文「标签：内容」形式的其它字段（时间、地点、联系人、名额…），来自后端 extra */
const keyFacts = computed(() => {
  const extra = detail.value?.extra
  if (!extra) return [] as Array<{ label: string; value: string }>
  const rows: Array<{ label: string; value: string }> = []
  for (const [label, value] of Object.entries(extra)) {
    const text = (Array.isArray(value) ? value.join('、') : (value ?? '')).trim()
    if (!text) continue
    rows.push({ label, value: text })
    if (rows.length >= 12) break
  }
  return rows
})

onMounted(() => {
  load()
  window.addEventListener('resize', measureBodyOverflow)
})
onBeforeUnmount(() => {
  window.removeEventListener('resize', measureBodyOverflow)
})
watch(
  () => route.params.id,
  () => {
    if (route.name === 'notice-detail') load()
  },
)
</script>

<template>
  <div class="zg-container detail-page">
    <!-- 加载中 -->
    <div v-if="loading" class="skeleton-card zg-card">
      <el-skeleton animated>
        <template #template>
          <el-skeleton-item variant="text" style="width: 40%; height: 22px" />
          <el-skeleton-item variant="text" style="width: 90%; height: 30px" />
          <el-skeleton-item variant="text" style="width: 100%; height: 16px" />
          <el-skeleton-item variant="text" style="width: 100%; height: 16px" />
          <el-skeleton-item variant="text" style="width: 70%; height: 16px" />
        </template>
      </el-skeleton>
    </div>

    <!-- 未找到 -->
    <EmptyState
      v-else-if="notFound"
      title="通知不存在或已下架"
      description="这条通知可能已被来源网站移除，返回首页看看其他机会吧"
    >
      <router-link to="/">
        <el-button type="primary">返回首页</el-button>
      </router-link>
    </EmptyState>

    <!-- 加载失败 -->
    <EmptyState v-else-if="loadError" title="内容加载失败" :description="loadError">
      <el-button type="primary" @click="load">重新加载</el-button>
    </EmptyState>

    <!-- 详情 -->
    <template v-else-if="detail">
      <!-- 第一部分：基本信息 -->
      <section class="section zg-card">
        <div class="head-row">
          <el-tag size="small" effect="plain">{{ detail.category }}</el-tag>
          <el-tag size="small" :type="aiStatusType" effect="light">{{ aiStatusLabel }}</el-tag>
          <DeadlineBadge :deadline-date="detail.deadline_date" />
        </div>
        <h1 class="detail-title">{{ detail.title }}</h1>
        <div class="meta-row">
          <span>🏷 {{ detail.source_name }}</span>
          <span>📅 发布于 {{ formatDateFull(detail.published_at) }}</span>
        </div>
      </section>

      <!-- 第二部分：AI 提取结果 -->
      <section class="section zg-card">
        <h2 class="section-title">AI 提取结果</h2>
        <el-descriptions :column="1" border>
          <el-descriptions-item label="AI 摘要">
            {{ orPending(detail.ai_status === 'done' ? detail.summary : null) }}
            <span v-if="detail.ai_status === 'pending'" class="hint">信息整理中</span>
            <span v-else-if="detail.ai_status === 'failed'" class="hint">
              AI 解析失败，以下字段可能缺失，请以原文为准
            </span>
          </el-descriptions-item>
          <el-descriptions-item label="参与对象">
            {{ joinOrPending(detail.audience) }}
          </el-descriptions-item>
          <el-descriptions-item label="报名截止">
            {{ detail.deadline_date ? formatDateFull(detail.deadline_date) : '待核实' }}
            <span v-if="detail.deadline_time" class="hint">{{ detail.deadline_time }}</span>
          </el-descriptions-item>
          <el-descriptions-item label="报名方式">
            {{ orPending(detail.application_method) }}
          </el-descriptions-item>
          <el-descriptions-item label="所需材料">
            <template v-if="detail.requirements && detail.requirements.length">
              <ul class="req-list">
                <li v-for="(r, i) in detail.requirements" :key="i">{{ r }}</li>
              </ul>
            </template>
            <span v-else>待核实</span>
          </el-descriptions-item>
          <el-descriptions-item label="信息状态">
            {{ aiStatusLabel }}
          </el-descriptions-item>
        </el-descriptions>
        <p class="disclaimer">
          以上为 AI 从原文提取的整理结果，仅供参考；无法确认的字段已标注「待核实」，请以原文为准。
        </p>
      </section>

      <!-- 第二部分之二：原文里直接写明的其它字段 -->
      <section v-if="keyFacts.length" class="section zg-card">
        <h2 class="section-title">原文关键信息</h2>
        <dl class="fact-list">
          <div v-for="fact in keyFacts" :key="fact.label" class="fact-row">
            <dt class="fact-key">{{ fact.label }}</dt>
            <dd class="fact-value">{{ fact.value }}</dd>
          </div>
        </dl>
        <p class="disclaimer">以上各条按原文「标签：内容」逐字摘录，整段照抄，未做归纳或推断。</p>
      </section>

      <!-- 第三部分：原文依据 -->
      <section id="evidence" class="section zg-card">
        <h2 class="section-title">原文依据</h2>
        <template v-if="detail.evidence && Object.keys(detail.evidence).length">
          <div v-for="(text, field) in detail.evidence" :key="field" class="evidence-item">
            <div class="evidence-head">
              <span class="evidence-field">{{ evidenceLabels[field] ?? field }}</span>
              <el-button link type="primary" size="small" @click="locateEvidence(text)">
                在正文中定位
              </el-button>
            </div>
            <blockquote class="evidence-quote" :class="{ active: activeEvidence === text }">
              「{{ text }}」
            </blockquote>
          </div>
        </template>
        <p v-else class="muted-text">暂无已核验的原文依据片段。</p>
      </section>

      <!-- 第四部分：原文正文（抓取清洗后的正文，用于原文打不开时核对） -->
      <section id="notice-body" class="section zg-card">
        <div class="body-head">
          <h2 class="section-title">原文正文</h2>
          <span class="body-source">抓取自 {{ detail.source_name }} · 仅做排版清洗</span>
        </div>

        <template v-if="bodyParagraphs.length">
          <div v-if="activeEvidence" class="highlight-tip">
            正在高亮「{{ activeEvidence }}」
            <el-button link type="primary" size="small" @click="activeEvidence = ''">取消高亮</el-button>
          </div>
          <div ref="bodyEl" class="body-text" :class="{ collapsed: bodyCollapsed }">
            <p v-for="(paragraph, i) in bodyParagraphs" :key="i">
              <template v-for="(seg, j) in paragraph" :key="j">
                <mark v-if="seg.hit" class="body-mark">{{ seg.text }}</mark>
                <template v-else>{{ seg.text }}</template>
              </template>
            </p>
          </div>
          <el-button v-if="bodyOverflow" link type="primary" @click="bodyExpanded = !bodyExpanded">
            {{ bodyExpanded ? '收起正文' : '展开全文' }}
          </el-button>
        </template>
        <p v-else class="muted-text">正文尚未采集完成，请点击「查看原文」前往来源网站。</p>

        <p class="disclaimer">
          正文由系统自动抓取，可能存在排版丢失或内容截断；如与来源页面不一致，以
          <a :href="detail.original_url" target="_blank" rel="noopener">原文</a> 为准。
        </p>

        <div v-if="detail.attachments?.length" class="attachments">
          <h3 class="attachment-title">附件 <span>{{ detail.attachments.length }}</span></h3>
          <div v-for="(att, i) in detail.attachments" :key="att.url" class="attachment">
            <div class="attachment-row">
              <button type="button" class="attachment-name" @click="toggleAttachment(i)">
                📎 {{ att.name }} <em>{{ openAttachmentIndex === i ? '收起' : '读取内容' }}</em>
              </button>
              <a :href="att.url" target="_blank" rel="noopener" class="attachment-open">打开原文件 ↗</a>
            </div>
            <div v-if="openAttachmentIndex === i" class="attachment-panel">
              <p v-if="attachmentLoading" class="muted-text">正在读取…</p>
              <pre v-else-if="attachmentText">{{ attachmentText }}</pre>
              <p v-else class="muted-text">{{ attachmentUnsupported || '这个文件暂时无法直接读取' }}</p>
            </div>
          </div>
        </div>
      </section>

      <!-- 第五部分：操作 -->
      <section class="section zg-card">
        <h2 class="section-title">操作</h2>
        <div class="action-row">
          <el-button type="primary" tag="a" :href="detail.original_url" target="_blank" rel="noopener">
            查看原文 ↗
          </el-button>
          <el-button :type="favorited ? 'warning' : 'default'" @click="onToggleFavorite">
            {{ favorited ? '★ 已收藏' : '☆ 收藏通知' }}
          </el-button>
          <router-link v-if="todoOfNotice" to="/week">
            <el-button type="success" plain>✓ 已在待办中，去日历 ↗</el-button>
          </router-link>
          <el-button v-else type="success" plain @click="onAddTodo">+ 加入我的待办</el-button>
        </div>
      </section>
    </template>
  </div>
</template>

<style scoped>
.detail-page {
  padding: 24px 20px 40px;
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.section {
  padding: 22px 24px;
}
.section-title {
  margin: 0 0 14px;
  font-size: 17px;
  font-weight: 700;
}
.head-row {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  margin-bottom: 10px;
}
.detail-title {
  margin: 0 0 12px;
  font-size: 22px;
  line-height: 1.4;
}
.meta-row {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 20px;
  color: var(--zg-text-secondary);
  font-size: 14px;
}
.hint {
  margin-left: 8px;
  color: var(--zg-text-secondary);
  font-size: 13px;
}
.req-list {
  margin: 0;
  padding-left: 18px;
}
.fact-list {
  margin: 0;
  display: grid;
  grid-template-columns: max-content 1fr;
  gap: 10px 18px;
  align-items: start;
}
.fact-row {
  display: contents;
}
.fact-key {
  margin: 0;
  color: var(--zg-text-secondary);
  font-size: 14px;
  white-space: nowrap;
}
.fact-value {
  margin: 0;
  font-size: 14.5px;
  line-height: 1.6;
  word-break: break-word;
}
.disclaimer {
  margin: 12px 0 0;
  font-size: 12.5px;
  color: var(--zg-text-secondary);
}
.attachments {
  margin-top: 20px;
  padding-top: 16px;
  border-top: 1px solid var(--zg-border);
}
.attachment-title {
  margin: 0 0 10px;
  font-size: 17px;
  font-weight: 700;
}
.attachment-title span {
  margin-left: 6px;
  font-size: 14px;
  color: var(--zg-text-secondary);
}
.attachment {
  border: 1px solid var(--zg-border);
  border-radius: 8px;
  padding: 10px 14px;
  margin-bottom: 8px;
}
.attachment-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
.attachment-name {
  flex: 1;
  min-width: 0;
  border: none;
  background: transparent;
  padding: 0;
  font: inherit;
  font-size: 15px;
  font-weight: 600;
  text-align: left;
  color: var(--zg-text);
  cursor: pointer;
}
.attachment-name em {
  margin-left: 8px;
  font-style: normal;
  font-size: 13px;
  font-weight: 400;
  color: var(--zg-primary);
}
.attachment-open {
  flex: 0 0 auto;
  font-size: 13px;
}
.attachment-panel {
  margin-top: 10px;
  padding-top: 10px;
  border-top: 1px dashed var(--zg-border);
}
.attachment-panel pre {
  margin: 0;
  max-height: 280px;
  overflow: auto;
  white-space: pre-wrap;
  word-break: break-word;
  font: inherit;
  font-size: 14px;
  line-height: 1.7;
}
.evidence-item {
  padding: 10px 0;
  border-bottom: 1px dashed var(--zg-border);
}
.evidence-item:last-child {
  border-bottom: none;
}
.evidence-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 4px;
}
.evidence-field {
  font-weight: 600;
  font-size: 13px;
  color: var(--zg-primary);
}
.evidence-quote {
  margin: 0;
  padding: 8px 14px;
  background: var(--zg-bg);
  border-left: 3px solid var(--zg-primary);
  border-radius: 6px;
  color: var(--zg-text);
  font-size: 14px;
}
.evidence-quote.active {
  border-left-color: var(--zg-accent);
  background: #fdf3e7;
}
.body-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
}
.body-source {
  font-size: 12.5px;
  color: var(--zg-text-secondary);
}
.highlight-tip {
  margin-bottom: 10px;
  padding: 6px 12px;
  background: #fdf3e7;
  border-radius: 6px;
  font-size: 13px;
  color: #8a5320;
}
.body-text {
  position: relative;
  font-size: 15px;
  line-height: 1.85;
  color: var(--zg-text);
  word-break: break-word;
}
.body-text p {
  margin: 0 0 12px;
  text-indent: 2em;
}
.body-text.collapsed {
  max-height: 240px;
  overflow: hidden;
}
.body-text.collapsed::after {
  content: '';
  position: absolute;
  left: 0;
  right: 0;
  bottom: 0;
  height: 64px;
  background: linear-gradient(to bottom, rgba(255, 255, 255, 0), #fff);
  pointer-events: none;
}
.body-mark {
  background: #ffe9c7;
  color: #7a4a10;
  padding: 1px 2px;
  border-radius: 3px;
}
.muted-text {
  color: var(--zg-text-secondary);
  font-size: 14px;
}
.action-row {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  align-items: center;
}
.skeleton-card {
  padding: 24px;
}
@media (max-width: 720px) {
  .section {
    padding: 16px 14px;
  }
  .detail-title {
    font-size: 18px;
  }
}
</style>
