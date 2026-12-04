import { beforeEach, describe, expect, it, vi } from 'vitest'
import {
  SOURCE_PREFS_EVENT,
  getSelectedSourceIds,
  hasNoSubscription,
  isSourceSubscribed,
  setSelectedSourceIds,
  subscribedSourceFilter,
  toggleSourceId,
} from '@/utils/sourcePrefs'

const ALL_IDS = [1, 2, 3]

beforeEach(() => {
  localStorage.clear()
})

describe('信息源订阅（localStorage）', () => {
  it('从未设置过时返回 null，且默认所有来源都已订阅', () => {
    expect(getSelectedSourceIds()).toBeNull()
    expect(isSourceSubscribed(1)).toBe(true)
    expect(isSourceSubscribed(99)).toBe(true)
  })

  it('首次取消订阅时，只有被点击的来源被移除，其余保持订阅', () => {
    const nowOn = toggleSourceId(2, ALL_IDS)
    expect(nowOn).toBe(false)
    expect(getSelectedSourceIds()).toEqual([1, 3])
    expect(isSourceSubscribed(2)).toBe(false)
    expect(isSourceSubscribed(1)).toBe(true)
  })

  it('再次切换可以恢复订阅', () => {
    toggleSourceId(2, ALL_IDS)
    expect(toggleSourceId(2)).toBe(true)
    expect(getSelectedSourceIds()).toEqual([1, 2, 3])
  })

  it('全部取消后返回空数组，且与「未设置」区分开', () => {
    setSelectedSourceIds([])
    expect(getSelectedSourceIds()).toEqual([])
    expect(isSourceSubscribed(1)).toBe(false)
  })

  it('脏数据降级为 null（视为全部订阅）', () => {
    localStorage.setItem('zhigeng_selectedSourceIds', '"oops"')
    expect(getSelectedSourceIds()).toBeNull()
  })

  it('只勾选一个来源时，请求过滤参数只含该来源（首页不再混入其他来源）', () => {
    setSelectedSourceIds([3])
    expect(subscribedSourceFilter()).toEqual([3])
    expect(hasNoSubscription()).toBe(false)
  })

  it('未设置过订阅时不加来源过滤，避免首页凭空变空', () => {
    expect(subscribedSourceFilter()).toBeUndefined()
    expect(hasNoSubscription()).toBe(false)
  })

  it('取消全部订阅时标记为空，首页应展示空态而不是全部通知', () => {
    setSelectedSourceIds([])
    expect(hasNoSubscription()).toBe(true)
  })

  it('订阅变化会广播事件，首页可据此重新拉数据', () => {
    const handler = vi.fn()
    window.addEventListener(SOURCE_PREFS_EVENT, handler)
    setSelectedSourceIds([5])
    expect(handler).toHaveBeenCalledTimes(1)
    window.removeEventListener(SOURCE_PREFS_EVENT, handler)
  })
})
