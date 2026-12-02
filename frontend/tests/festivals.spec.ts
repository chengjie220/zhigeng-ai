/** 节日与节气：日期换算交给 lunar-javascript，这里只验分类与展示文案 */
import { describe, expect, it } from 'vitest'
import { dayInfoOf, todayHeadline } from '@/utils/festivals'

describe('节日与节气', () => {
  it('国庆节归为法定节日', () => {
    const info = dayInfoOf('2026-10-01')
    const mark = info.marks.find((m) => m.name === '国庆节')
    expect(mark).toBeDefined()
    expect(mark?.kind).toBe('holiday')
  })

  it('农历节日按当年实际日期换算（2026 春节 2 月 17 日）', () => {
    const info = dayInfoOf('2026-02-17')
    expect(info.marks[0]).toEqual({ name: '春节', kind: 'holiday' })
    // 前一天是除夕
    expect(dayInfoOf('2026-02-16').marks[0].name).toBe('除夕')
  })

  it('中秋、端午这类农历节日不写死日期', () => {
    expect(dayInfoOf('2026-09-25').marks[0].name).toBe('中秋节')
    expect(dayInfoOf('2026-06-19').marks[0].name).toBe('端午节')
  })

  it('清明是节气，但按节日对待', () => {
    const info = dayInfoOf('2026-04-05')
    expect(info.marks[0]).toEqual({ name: '清明', kind: 'holiday' })
  })

  it('普通节气标为 term，不会冒充节日', () => {
    const info = dayInfoOf('2026-03-20')
    const term = info.marks.find((m) => m.name === '春分')
    expect(term?.kind).toBe('term')
    // 同一天还有龙头节时，节日排在节气前面
    expect(info.marks[0].name).toBe('龙头节')
    expect(info.marks.length).toBe(2)
  })

  it('普通日子没有节日，但带农历日', () => {
    const info = dayInfoOf('2026-07-15')
    expect(info.marks).toEqual([])
    expect(info.lunar.length).toBeGreaterThan(0)
  })

  it('农历初一显示月份而不是「初一」', () => {
    // 2026-08-13 为农历七月初一
    expect(dayInfoOf('2026-08-13').lunar).toBe('七月')
  })

  it('格式不对时安静返回空，不抛错', () => {
    expect(dayInfoOf('2026/10/01').marks).toEqual([])
    expect(dayInfoOf('').marks).toEqual([])
  })

  it('同一天重复查询结果一致', () => {
    expect(dayInfoOf('2026-10-01')).toEqual(dayInfoOf('2026-10-01'))
  })
})

describe('今天是什么日子', () => {
  it('节日当天直接说出来', () => {
    expect(todayHeadline(new Date(2026, 9, 1))).toContain('今天是国庆节')
  })

  it('普通日子给农历，不给空话', () => {
    const text = todayHeadline(new Date(2026, 11, 2))
    expect(text).toContain('12 月 2 日')
    expect(text).toContain('农历')
  })
})
