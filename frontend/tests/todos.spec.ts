/** 待办：时间计算、存取、过滤与转日历事件 */
import { beforeEach, describe, expect, it } from 'vitest'
import {
  TODO_KEY,
  applyDraft,
  atLocal,
  createTodo,
  localStamp,
  overdueTodos,
  readTodos,
  remindAtOf,
  sortTodos,
  todosInRange,
  todosOnDate,
  toCalendarEvents,
  writeTodos,
} from '@/utils/todos'
import type { Todo, TodoDraft } from '@/types/todo'

const draft = (patch: Partial<TodoDraft> = {}): TodoDraft => ({
  title: '提交作品',
  date: '2026-12-05',
  time: '15:30',
  note: '',
  remind: 'same-day',
  remindAt: null,
  ...patch,
})

beforeEach(() => {
  localStorage.clear()
})

describe('提醒时刻计算', () => {
  it('当天提醒固定落在 09:00，避免半夜响', () => {
    expect(remindAtOf('2026-12-05', '15:30', 'same-day')).toBe('2026-12-05T09:00')
    expect(remindAtOf('2026-12-05', null, 'same-day')).toBe('2026-12-05T09:00')
  })

  it('提前一小时基于具体时间', () => {
    expect(remindAtOf('2026-12-05', '15:30', '1h')).toBe('2026-12-05T14:30')
  })

  it('没有具体时间时，提前一小时按 09:00 基准 → 08:00', () => {
    expect(remindAtOf('2026-12-05', null, '1h')).toBe('2026-12-05T08:00')
  })

  it('提前一天跨回前一天', () => {
    expect(remindAtOf('2026-12-05', '15:30', '1d')).toBe('2026-12-04T15:30')
    expect(remindAtOf('2026-12-01', '09:00', '1d')).toBe('2026-11-30T09:00')
  })

  it('不提醒与非法自定义都返回 null', () => {
    expect(remindAtOf('2026-12-05', '15:30', 'none')).toBeNull()
    expect(remindAtOf('2026-12-05', '15:30', 'custom', '')).toBeNull()
    expect(remindAtOf('2026-12-05', '15:30', 'custom', '2026-12-04T20:00')).toBe('2026-12-04T20:00')
  })

  it('本地时间戳不带时区偏移', () => {
    const d = atLocal('2026-12-05', '15:30')!
    expect(localStamp(d)).toBe('2026-12-05T15:30')
  })
})

describe('待办增改与存储', () => {
  it('创建时补 id、去空格、算好提醒时刻', () => {
    const todo = createTodo(draft({ title: '  交实验报告  ' }))
    expect(todo.id).toBeTruthy()
    expect(todo.title).toBe('交实验报告')
    expect(todo.done).toBe(false)
    expect(todo.remindAt).toBe('2026-12-05T09:00')
  })

  it('改了时间后提醒时刻要跟着变', () => {
    const todo = createTodo(draft({ remind: '1h' }))
    expect(todo.remindAt).toBe('2026-12-05T14:30')
    const next = applyDraft(todo, draft({ time: '20:00', remind: '1h' }))
    expect(next.remindAt).toBe('2026-12-05T19:00')
    expect(next.id).toBe(todo.id)
  })

  it('读写往返一致', () => {
    const todo = createTodo(draft())
    writeTodos([todo])
    expect(readTodos()).toEqual([todo])
  })

  it('脏数据不抛异常，按空列表处理', () => {
    localStorage.setItem(TODO_KEY, '{ not json')
    expect(readTodos()).toEqual([])
    localStorage.setItem(TODO_KEY, JSON.stringify([{ title: '缺 id' }]))
    expect(readTodos()).toEqual([])
  })
})

describe('查询与排序', () => {
  const list: Todo[] = [
    { ...createTodo(draft({ date: '2026-12-06', title: '周日的事' })) },
    { ...createTodo(draft({ date: '2026-12-05', title: '整日', time: null })) },
    { ...createTodo(draft({ date: '2026-12-05', title: '下午', time: '15:30' })) },
    { ...createTodo(draft({ date: '2026-12-01', title: '上周逾期', time: null })) },
  ]

  it('按日期升序，同天有时间的在前', () => {
    expect(sortTodos(list).map((t) => t.title)).toEqual(['上周逾期', '下午', '整日', '周日的事'])
  })

  it('按周过滤包含首尾两天', () => {
    const got = todosInRange(list, '2026-12-05', '2026-12-11')
    expect(got.map((t) => t.title).sort()).toEqual(['下午', '周日的事', '整日'].sort())
    expect(todosInRange(list, '2026-12-07', '2026-12-11')).toHaveLength(0)
  })

  it('按日过滤', () => {
    expect(todosOnDate(list, '2026-12-05')).toHaveLength(2)
    expect(todosOnDate(list, '2026-12-07')).toHaveLength(0)
  })

  it('逾期只看未完成的过去待办', () => {
    const done = { ...list[3], done: true }
    expect(overdueTodos([...list, done], '2026-12-05').map((t) => t.title)).toEqual(['上周逾期'])
  })

  it('转日历事件：kind=todo、带 todo_id、标签区分已完成', () => {
    const [pending, finished] = toCalendarEvents([
      createTodo(draft()),
      { ...createTodo(draft()), done: true },
    ])
    expect(pending.kind).toBe('todo')
    expect(pending.todo_id).toBeTruthy()
    expect(pending.notice_id).toBe(0)
    expect(pending.label).toBe('待办')
    expect(finished.label).toBe('已完成')
    expect(finished.done).toBe(true)
  })
})
