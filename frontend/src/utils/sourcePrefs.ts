/**
 * 信息源订阅偏好（localStorage 持久化）。
 * null 表示用户从未设置过（首页默认显示全部来源）；
 * 空数组表示用户取消了全部订阅。
 */
const KEY = 'zhigeng_selectedSourceIds'

/** 订阅变化事件：同一页面内切换订阅后，首页等视图可以立即刷新 */
export const SOURCE_PREFS_EVENT = 'zg:source-prefs-changed'

export function getSelectedSourceIds(): number[] | null {
  try {
    const raw = localStorage.getItem(KEY)
    if (raw === null) return null
    const parsed: unknown = JSON.parse(raw)
    if (!Array.isArray(parsed)) return null
    return parsed.filter((n): n is number => typeof n === 'number')
  } catch {
    return null
  }
}

export function setSelectedSourceIds(ids: number[]): void {
  localStorage.setItem(KEY, JSON.stringify(ids))
  if (typeof window !== 'undefined') {
    window.dispatchEvent(new CustomEvent(SOURCE_PREFS_EVENT, { detail: ids }))
  }
}

/**
 * 请求层的订阅过滤参数：
 * 返回 undefined 表示「不限制来源」（未设置过或订阅为空），否则返回来源 ID 列表。
 */
export function subscribedSourceFilter(): number[] | undefined {
  const ids = getSelectedSourceIds()
  return ids && ids.length > 0 ? ids : undefined
}

/** 是否需要展示「一条都没订阅」空态（订阅列表显式存了空数组） */
export function hasNoSubscription(): boolean {
  const ids = getSelectedSourceIds()
  return ids !== null && ids.length === 0
}

/**
 * 切换单个来源的订阅状态，返回切换后的状态。
 * allSourceIds：当前全部来源 ID。首次操作（尚未写过 localStorage）时会用它
 * 把「全部订阅」展开成显式列表，否则取消一个来源会误伤其他所有来源。
 */
export function toggleSourceId(id: number, allSourceIds: number[] = []): boolean {
  const current = getSelectedSourceIds()
  const set = new Set(current ?? allSourceIds)
  if (set.has(id)) {
    set.delete(id)
  } else {
    set.add(id)
  }
  // 排序后写入，保证同一订阅组合的存储结果稳定
  const next = [...set].sort((a, b) => a - b)
  setSelectedSourceIds(next)
  return set.has(id)
}

export function isSourceSubscribed(id: number): boolean {
  const current = getSelectedSourceIds()
  if (current === null) return true
  return current.includes(id)
}
