import { beforeEach, describe, expect, it, vi } from 'vitest'
import {
  SOURCE_PREFS_EVENT,
  addSourceToSubscription,
  getSelectedSourceIds,
  hasNoSubscription,
  isSourceSubscribed,
  removeSourceFromSubscription,
  repairNewSources,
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

  it('新加的信息源会并入已存的订阅清单，首页才不会把它过滤掉', () => {
    setSelectedSourceIds([1, 2])
    addSourceToSubscription(9)
    expect(getSelectedSourceIds()).toEqual([1, 2, 9])
    // 已在清单里不重复加
    addSourceToSubscription(9)
    expect(getSelectedSourceIds()).toEqual([1, 2, 9])
    // 从未设置过＝全部来源，不需要动 localStorage
    localStorage.clear()
    addSourceToSubscription(9)
    expect(getSelectedSourceIds()).toBeNull()
  })

  it('老版本订阅清单会自动补上此后新增的来源，且不误解已取消的来源', () => {
    setSelectedSourceIds([1, 6])
    repairNewSources([1, 6, 9, 10])
    expect(getSelectedSourceIds()).toEqual([1, 6, 9, 10])
    // 用户随后取消订阅，再跑一次不会把它加回来
    toggleSourceId(10)
    repairNewSources([1, 6, 9, 10])
    expect(getSelectedSourceIds()).toEqual([1, 6, 9])
  })

  it('显式取消全部订阅时不会被自动补订阅', () => {
    setSelectedSourceIds([])
    repairNewSources([1, 2, 3])
    expect(getSelectedSourceIds()).toEqual([])
  })

  it('删除来源后把它从订阅清单里摘掉，其余来源不受影响', () => {
    setSelectedSourceIds([1, 2, 3])
    removeSourceFromSubscription(2)
    expect(getSelectedSourceIds()).toEqual([1, 3])
  })

  it('删除的来源本来就不在清单里时不做任何改动', () => {
    setSelectedSourceIds([1, 3])
    removeSourceFromSubscription(2)
    expect(getSelectedSourceIds()).toEqual([1, 3])
    // 从未设置过订阅（null）时也不该被写成空数组
    localStorage.clear()
    removeSourceFromSubscription(2)
    expect(getSelectedSourceIds()).toBeNull()
  })
})
