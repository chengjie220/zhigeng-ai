<script setup lang="ts">
import { computed } from 'vue'
import type { NoticeItem } from '@/types/notice'
import DeadlineBadge from './DeadlineBadge.vue'
import { formatDate } from '@/utils/date'

const props = defineProps<{
  notice: NoticeItem
  favorited: boolean
  /** 当前搜索词，用于高亮正文命中片段 */
  keyword?: string
}>()

const emit = defineEmits<{
  toggleFavorite: [id: number]
}>()

/** AI 未完成时的摘要占位 */
const summaryText = computed(() => {
  if (props.notice.ai_status === 'pending') return '信息整理中，AI 正在解析这条通知…'
  if (props.notice.ai_status === 'failed') return 'AI 解析失败，可点击「查看详情」查看原文信息。'
  return props.notice.summary
})

/** 当前搜索词数组（去空、去重） */
const searchTerms = computed(() => {
  const raw = (props.keyword || '').trim()
  if (!raw) return []
  return [...new Set(raw.split(/[\s\u3000,，、+]+/).map((t) => t.trim()).filter(Boolean))]
})

/**
 * 把文本按关键词切成 [{ text, hit }]，模板里用 span 包高亮。
 * 不走 v-html——正文来自外部页面，拼 HTML 会有注入风险。
 */
function splitHighlight(raw: string, terms: string[]): Array<{ text: string; hit: boolean }> {
  if (!raw) return []
  if (!terms.length) return [{ text: raw, hit: false }]

  // 按所有词的出现位置切成区间，避免长短词互相覆盖
  const marks: Array<[number, number]> = []
  const low = raw.toLowerCase()
  for (const term of terms) {
    const t = term.toLowerCase()
    let from = 0
    while (from < low.length) {
      const at = low.indexOf(t, from)
      if (at < 0) break
      marks.push([at, at + t.length])
      from = at + t.length
    }
  }
  if (!marks.length) return [{ text: raw, hit: false }]

  marks.sort((a, b) => a[0] - b[0])
  const merged: Array<[number, number]> = []
  for (const [s, e] of marks) {
    const last = merged[merged.length - 1]
    if (last && s <= last[1]) last[1] = Math.max(last[1], e)
    else merged.push([s, e])
  }

  const parts: Array<{ text: string; hit: boolean }> = []
  let cursor = 0
  for (const [s, e] of merged) {
    if (s > cursor) parts.push({ text: raw.slice(cursor, s), hit: false })
    parts.push({ text: raw.slice(s, e), hit: true })
    cursor = e
  }
  if (cursor < raw.length) parts.push({ text: raw.slice(cursor), hit: false })
  return parts
}

/** 摘要行：命中就在摘要里高亮，比另起一段片段更省地方 */
const summaryParts = computed(() => splitHighlight(summaryText.value, searchTerms.value))

/**
 * 正文片段只在「摘要没命中、词只出现在正文」时显示。
 * 否则摘要和片段是同一句话，重复占位。
 */
const snippetParts = computed(() => {
  const raw = (props.notice.match_snippet || '').trim()
  const terms = searchTerms.value
  if (!raw || !terms.length) return []  // 片段只服务于搜索，平时不占地方
  if (summaryParts.value.some((p) => p.hit)) return []
  return splitHighlight(raw, terms)
})

const aiTag = computed(() => {
  if (props.notice.ai_status === 'pending') return { text: '信息整理中', type: 'info' as const }
  if (props.notice.ai_status === 'failed') return { text: '解析失败', type: 'danger' as const }
  return null
})
</script>

<template>
  <article class="notice-card zg-card">
    <div class="card-top">
      <el-tag size="small" effect="plain" disable-transitions>{{ notice.category }}</el-tag>
      <el-tag v-if="aiTag" size="small" :type="aiTag.type" effect="light" disable-transitions>
        {{ aiTag.text }}
      </el-tag>
      <DeadlineBadge :deadline-date="notice.deadline_date" />
    </div>

    <router-link :to="`/notice/${notice.id}`" class="card-title">
      {{ notice.title }}
    </router-link>

    <p class="card-summary">
      <template v-for="(part, i) in summaryParts" :key="i">
        <mark v-if="part.hit">{{ part.text }}</mark>
        <template v-else>{{ part.text }}</template>
      </template>
    </p>

    <p v-if="snippetParts.length" class="card-snippet">
      <span class="snippet-label">正文命中</span>
      <span class="snippet-text">
        <template v-for="(part, i) in snippetParts" :key="i">
          <mark v-if="part.hit">{{ part.text }}</mark>
          <template v-else>{{ part.text }}</template>
        </template>
      </span>
    </p>

    <div class="card-meta">
      <span class="meta-item" :title="notice.source_name">🏷 {{ notice.source_name }}</span>
      <span class="meta-item">📅 发布于 {{ formatDate(notice.published_at) }}</span>
      <span v-if="notice.deadline_date" class="meta-item">
        ⏰ 截止 {{ formatDate(notice.deadline_date) }}
      </span>
      <span v-else class="meta-item muted">⏰ 截止待核实</span>
    </div>

    <div class="card-actions">
      <el-button
        size="small"
        :type="favorited ? 'warning' : 'default'"
        plain
        @click="emit('toggleFavorite', notice.id)"
      >
        {{ favorited ? '★ 已收藏' : '☆ 收藏' }}
      </el-button>
      <router-link :to="`/notice/${notice.id}`">
        <el-button size="small" type="primary" plain>查看详情</el-button>
      </router-link>
    </div>
  </article>
</template>

<style scoped>
.notice-card {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 18px 20px;
  transition: box-shadow 0.2s ease, transform 0.2s ease;
}
.notice-card:hover {
  box-shadow: 0 6px 18px rgba(34, 48, 43, 0.1);
  transform: translateY(-2px);
}
.card-top {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.card-title {
  font-size: 17px;
  font-weight: 700;
  color: var(--zg-text);
  line-height: 1.45;
  text-decoration: none;
}
.card-title:hover {
  color: var(--zg-primary);
  text-decoration: none;
}
.card-summary {
  margin: 0;
  color: var(--zg-text-secondary);
  font-size: 14px;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
.card-snippet {
  margin: 0;
  padding: 7px 10px;
  border-radius: 6px;
  background: #f7faf5;
  border-left: 2px solid var(--zg-primary, #2f7d5d);
  color: var(--zg-text-secondary);
  font-size: 13px;
  line-height: 1.6;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
.snippet-label {
  margin-right: 6px;
  padding: 1px 5px;
  border-radius: 3px;
  background: #e6f0ea;
  color: var(--zg-primary, #2f7d5d);
  font-size: 11px;
  white-space: nowrap;
}
.card-summary mark,
.card-snippet mark {
  background: #fff2c2;
  color: inherit;
  padding: 0 1px;
  border-radius: 2px;
}
.card-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 6px 16px;
  font-size: 13px;
  color: var(--zg-text-secondary);
}
.meta-item.muted {
  opacity: 0.75;
}
.card-actions {
  display: flex;
  gap: 10px;
  align-items: center;
  margin-top: 2px;
}
@media (max-width: 540px) {
  .notice-card {
    padding: 14px 14px;
  }
  .card-title {
    font-size: 15.5px;
  }
}
</style>
