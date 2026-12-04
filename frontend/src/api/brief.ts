import { getNotices, getNoticeDetail } from './notices'
import { getSources } from './sources'
import { getSelectedSourceIds, subscribedSourceFilter } from '@/utils/sourcePrefs'
import type { NoticeDetail, NoticeItem, SourceItem } from '@/types/notice'
import { buildBriefActions, countRecentNotices, type BriefAction } from '@/utils/brief'

/** 首页简报所需的全部数据，由现有接口组合而成，无需后端新增接口 */
export interface BriefData {
  total: number
  urgentTotal: number
  recentTotal: number
  unknownTotal: number
  sourceCount: number
  actions: BriefAction[]
  latest: NoticeItem[]
  sources: SourceItem[]
}

/**
 * 拉取简报数据。
 * 详情接口逐条请求，单条失败不影响整份简报（降级为「待核实」）。
 */
export async function getBriefData(category?: string): Promise<BriefData> {
  // 简报与首页口径一致：只看已订阅来源
  const scoped = category ? { category, source_ids: subscribedSourceFilter() } : { source_ids: subscribedSourceFilter() }
  const [urgentResp, unknownResp, publishedResp, totalResp, sources] = await Promise.all([
    getNotices({ ...scoped, deadline_status: 'urgent', sort: 'deadline', page_size: 6 }),
    getNotices({ ...scoped, deadline_status: 'unknown', page_size: 1 }),
    getNotices({ ...scoped, sort: 'published', page_size: 50 }),
    category ? getNotices({ ...scoped, page_size: 1 }) : Promise.resolve(null),
    getSources().catch(() => [] as SourceItem[]),
  ])

  const actionItems = urgentResp.items.slice(0, 3)
  const settled = await Promise.allSettled(actionItems.map((n) => getNoticeDetail(n.id)))
  const detailsById = new Map<number, NoticeDetail>()
  settled.forEach((result, i) => {
    if (result.status === 'fulfilled') detailsById.set(actionItems[i].id, result.value)
  })

  const selectedIds = getSelectedSourceIds()
  return {
    total: totalResp?.total ?? publishedResp.total,
    urgentTotal: urgentResp.total,
    recentTotal: countRecentNotices(publishedResp.items),
    unknownTotal: unknownResp.total,
    sourceCount: selectedIds === null
      ? sources.length
      : sources.filter((s) => selectedIds.includes(s.id)).length,
    actions: buildBriefActions(urgentResp.items, detailsById, 3),
    latest: publishedResp.items.slice(0, 5),
    sources,
  }
}
