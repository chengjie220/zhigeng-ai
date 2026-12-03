import request from './request'
import { mockPushes } from './mock/data'
import { USE_MOCK } from './notices'
import type { PushEventItem } from '@/types/notice'

function delay<T>(data: T, ms = 150): Promise<T> {
  return new Promise((resolve) => setTimeout(() => resolve(data), ms))
}

/** 站内推送列表（右上角铃铛轮询） */
export async function getPushes(limit = 30): Promise<PushEventItem[]> {
  if (USE_MOCK) return delay([...mockPushes])
  return (await request.get('/pushes', { params: { limit } })) as PushEventItem[]
}

/** 标记推送已读；不传 ids 则全部已读 */
export async function markPushesRead(ids?: number[]): Promise<void> {
  if (USE_MOCK) return
  await request.post('/pushes/read', { ids: ids ?? null })
}

/** 手动触发一次公众号新推文复查 */
export async function checkWechatNow(): Promise<{ checked: number; new: number }> {
  if (USE_MOCK) return delay({ checked: 1, new: 0 }, 300)
  return (await request.post('/pushes/check')) as { checked: number; new: number }
}
