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

/**
 * 新加一个信息源后把它并入订阅。
 * 存过订阅列表的用户，localStorage 里是一份显式 ID 清单，新来源不在清单里，
 * 首页就会把它整站过滤掉——刚加完却「一条都看不到」正是这么来的。
 * 没存过时本来就是「全部来源」，无需处理。
 */
export function addSourceToSubscription(id: number): void {
  const current = getSelectedSourceIds()
  if (current === null || current.includes(id)) return
  setSelectedSourceIds([...current, id].sort((a, b) => a - b))
}

/**
 * 来源被删除后，把它从订阅清单里摘掉。
 * 不清理的话，localStorage 里会留一个永远不存在的 ID；
 * 之后通过「取消全部 → 加回来」的一些路径会让首页误以为还有筛选条件。
 */
export function removeSourceFromSubscription(id: number): void {
  const current = getSelectedSourceIds()
  if (current === null || !current.includes(id)) return
  setSelectedSourceIds(current.filter((n) => n !== id))
}

const REPAIR_KEY = 'zhigeng_source_repair'
const REPAIR_VERSION = 'v1'

/**
 * 一次性补齐：老版本只能用「开关」订阅，新增来源不会进清单，于是新加的公号在首页整站消失。
 * 判断依据是 ID 比清单里最大的还大——那必定是清单存下之后才出现的来源；
 * 老来源即使被取消订阅，ID 也不会超过这个上界，不会被误解回来。
 */
export function repairNewSources(allIds: number[]): void {
  try {
    if (localStorage.getItem(REPAIR_KEY) === REPAIR_VERSION) return
    const current = getSelectedSourceIds()
    // 从未设置过＝全部来源；显式清空＝用户就要全部不订，这两种都不该动
    if (current === null || current.length === 0) {
      localStorage.setItem(REPAIR_KEY, REPAIR_VERSION)
      return
    }
    const upper = Math.max(...current)
    const newcomers = allIds.filter((id) => id > upper && !current.includes(id))
    if (newcomers.length) {
      setSelectedSourceIds([...current, ...newcomers].sort((a, b) => a - b))
    }
    localStorage.setItem(REPAIR_KEY, REPAIR_VERSION)
  } catch {
    /* 存储不可用时按未设置处理，首页会退回「全部来源」 */
  }
}
