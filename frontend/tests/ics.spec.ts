/** 导出 .ics：结构正确、整日事件不臆造钟点、特殊字符按 RFC 5545 转义 */
import { describe, expect, it } from 'vitest'
import { buildIcs, icsFileName } from '@/utils/todos'
import type { CalendarEvent } from '@/types/calendar'

const event = (patch: Partial<CalendarEvent> = {}): CalendarEvent => ({
  date: '2026-12-05',
  notice_id: 12,
  title: '华灿奖作品提交',
  category: '竞赛',
  source_name: '学科竞赛网',
  kind: 'deadline',
  time: '17:00',
  label: '截止',
  ...patch,
})

describe('导出 ics', () => {
  it('生成合法的 VCALENDAR 骨架，行尾是 CRLF', () => {
    const ics = buildIcs([event()])
    expect(ics.startsWith('BEGIN:VCALENDAR\r\n')).toBe(true)
    expect(ics.trimEnd().endsWith('END:VCALENDAR')).toBe(true)
    expect(ics).toContain('VERSION:2.0')
    expect(ics).toContain('BEGIN:VEVENT')
    expect(ics).toContain('END:VEVENT')
  })

  it('有具体时间的事件用本地时间，并提前 30 分钟提醒', () => {
    const ics = buildIcs([event()])
    expect(ics).toContain('DTSTART:20261205T170000')
    expect(ics).toContain('DTEND:20261205T180000')
    expect(ics).toContain('TRIGGER:-PT30M')
  })

  it('没有时间的事件写成整日事件，不补假的钟点', () => {
    const ics = buildIcs([event({ time: null, label: '截止' })])
    expect(ics).toContain('DTSTART;VALUE=DATE:20261205')
    expect(ics).not.toContain('DTSTART:20261205T')
    // 整日事件的提醒用绝对时刻，格式固定为 UTC
    expect(ics).toMatch(/TRIGGER;VALUE=DATE-TIME:\d{8}T\d{6}Z/)
  })

  it('逗号分号换行按 RFC 5545 转义', () => {
    const ics = buildIcs([event({ title: '交材料;含,逗号\n换行' })])
    expect(ics).toContain('\\;')
    expect(ics).toContain('\\,')
    expect(ics).toContain('\\n')
  })

  it('待办与通知的 UID 各自唯一', () => {
    const ics = buildIcs([
      event({ kind: 'todo', todo_id: 'abc', notice_id: 0, label: '待办' }),
      event(),
    ])
    expect(ics).toContain('UID:todo-abc@zhigeng')
    expect(ics).toContain('UID:notice-12-2026-12-05-deadline@zhigeng')
  })

  it('空清单也生成可解析的空日历', () => {
    const ics = buildIcs([])
    expect(ics).toContain('BEGIN:VCALENDAR')
    expect(ics).not.toContain('BEGIN:VEVENT')
  })

  it('文件名带周起始日', () => {
    expect(icsFileName('2026-11-30')).toBe('zhigeng-week-2026-11-30.ics')
  })
})
