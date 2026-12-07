import { describe, expect, it } from 'vitest'
import {
  buildMonthDays,
  monthLabel,
  shiftMonth,
  startOfMonth,
  toISODate,
  weeksCoveringMonth,
} from '@/utils/weekGrid'
import type { CalendarEvent } from '@/types/calendar'

const ev = (p: Partial<CalendarEvent>): CalendarEvent => ({
  date: '2026-12-10',
  notice_id: 1,
  title: '通知',
  category: '竞赛',
  source_name: '官网',
  kind: 'deadline',
  time: null,
  label: '截止',
  ...p,
})

describe('月视图网格', () => {
  it('任意日期都能取到当月 1 号', () => {
    expect(toISODate(startOfMonth(new Date(2026, 11, 7)))).toBe('2026-12-01')
    expect(toISODate(startOfMonth(new Date(2026, 11, 31)))).toBe('2026-12-01')
  })

  it('跨年翻月不会因为月末天数溢出', () => {
    expect(toISODate(shiftMonth(new Date(2026, 11, 1), 1))).toBe('2027-01-01')
    expect(toISODate(shiftMonth(new Date(2026, 0, 31), -1))).toBe('2025-12-01')
  })

  it('月标题按中文习惯', () => {
    expect(monthLabel(new Date(2026, 11, 1))).toBe('2026年12月')
  })

  it('覆盖 2026 年 12 月需要 5 周（11/30 起）', () => {
    const weeks = weeksCoveringMonth(new Date(2026, 11, 7))
    expect(weeks).toHaveLength(5)
    expect(weeks[0]).toBe('2026-11-30')
  })

  it('固定 42 格，标出属于本月的 31 天', () => {
    const cells = buildMonthDays(new Date(2026, 11, 7), [])
    expect(cells).toHaveLength(42)
    expect(cells.filter((c) => c.inMonth)).toHaveLength(31)
    expect(cells[0].weekday).toBe('周一')
  })

  it('事件挂到对应日期，同日按时间排序', () => {
    const cells = buildMonthDays(new Date(2026, 11, 7), [
      ev({ notice_id: 2, title: 'B', time: '18:00' }),
      ev({ notice_id: 1, title: 'A', time: '09:00', kind: 'event' }),
    ])
    const day = cells.find((c) => c.date === '2026-12-10')
    expect(day?.events.map((e) => e.title)).toEqual(['A', 'B'])
  })

  it('相邻月份的补位格不丢事件，只是标记为非本月', () => {
    const cells = buildMonthDays(new Date(2026, 11, 7), [
      ev({ date: '2026-11-30', title: '上月最后一天' }),
    ])
    const cell = cells.find((c) => c.date === '2026-11-30')
    expect(cell?.inMonth).toBe(false)
    expect(cell?.events).toHaveLength(1)
  })
})
