import request from './request'
import {
  mockCheckWechatAccount,
  mockDiscoverWechat,
  mockProbeSource,
  mockSources,
  mockSourceSearchResults,
  mockWechatSuggestions,
} from './mock/data'
import { USE_MOCK } from './notices'
import type {
  SourceCreatePayload,
  SourceItem,
  SourceProbeResult,
  SourceSearchResult,
  WechatAccountCheckResult,
  WechatAccountSuggestion,
  WechatDiscoverResult,
} from '@/types/notice'

function delay<T>(data: T, ms = 200): Promise<T> {
  return new Promise((resolve) => setTimeout(() => resolve(data), ms))
}

/** 获取预置信息源列表 */
export async function getSources(): Promise<SourceItem[]> {
  if (USE_MOCK) return delay([...mockSources])
  return (await request.get('/sources')) as SourceItem[]
}

/** 联网按关键词搜索校园网站候选 */
export async function searchSourceSites(keyword: string): Promise<SourceSearchResult[]> {
  if (!keyword.trim()) return []
  if (USE_MOCK) {
    const kw = keyword.trim().toLowerCase()
    const matched = mockSourceSearchResults.filter((s) =>
      `${s.title}${s.snippet}${s.domain}`.toLowerCase().includes(kw),
    )
    return delay(matched.length ? matched : mockSourceSearchResults)
  }
  return (await request.get('/sources/search', { params: { q: keyword.trim() } })) as SourceSearchResult[]
}

/** 探测网址是否像通知列表页 */
export async function probeSourceUrl(url: string): Promise<SourceProbeResult> {
  if (USE_MOCK) return delay(mockProbeSource(url))
  return (await request.get('/sources/probe', { params: { url } })) as SourceProbeResult
}

/** 公众号输入框推荐列表 */
export async function suggestWechatAccounts(q = ''): Promise<WechatAccountSuggestion[]> {
  if (USE_MOCK) {
    const kw = q.trim().toLowerCase()
    const matched = mockWechatSuggestions.filter(
      (s) => s.name.toLowerCase().includes(kw) || s.category.toLowerCase().includes(kw),
    )
    return delay(matched)
  }
  return (await request.get('/sources/wechat/suggest', { params: { q } })) as WechatAccountSuggestion[]
}

/** 添加前确认公众号存在 */
export async function checkWechatAccount(name: string): Promise<WechatAccountCheckResult> {
  if (!name.trim()) {
    return { name: '', exists: false, matched: '', source: '', reason: '请填写公众号名称' }
  }
  if (USE_MOCK) return delay(mockCheckWechatAccount(name), 200)
  return (await request.get('/sources/wechat/check', {
    params: { name: name.trim() },
  })) as WechatAccountCheckResult
}

/** 按公众号名 + 关键词公开检索文章（只读） */
export async function discoverWechatAccount(
  name: string,
  keywords: string[],
): Promise<WechatDiscoverResult> {
  if (!name.trim()) return { account: '', keywords, ok: false, reason: '', articles: [] }
  if (USE_MOCK) return delay(mockDiscoverWechat(name, keywords), 400)
  return (await request.get('/sources/wechat/discover', {
    params: { name: name.trim(), keywords: keywords.join(',') },
  })) as WechatDiscoverResult
}

/** 添加自定义信息源 */
export async function createSource(payload: SourceCreatePayload): Promise<SourceItem> {
  if (USE_MOCK) {
    return delay({
      id: Date.now(),
      name: payload.name,
      url: payload.url,
      content_types: payload.content_types || '自定义来源',
      last_synced_at: null,
      enabled: true,
      is_custom: true,
      monitor: payload.monitor ?? true,
      keywords: payload.keywords ?? [],
    })
  }
  return (await request.post('/sources', payload)) as SourceItem
}
