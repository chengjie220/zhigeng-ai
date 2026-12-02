/**
 * 待办的读写与时间计算（纯函数，便于单测）。
 * 存储只用 localStorage：项目没有账户体系，换设备不同步是已知边界。
 */
import type { CalendarEvent } from '@/types/calendar'
import type { RemindKind, Todo, TodoDraft } from '@/types/todo'

export const TODO_KEY = 'zhigeng_todos'
export const NOTIFIED_KEY = 'zhigeng_todo_notified'
export const BANNER_MUTED_KEY = 'zhigeng_todo_banner_muted'

/** 没有具体时间的待办，按当天 09:00 算提醒基准 */
const FALLBACK_TIME = '09:00'

function pad(n: number): string {
  return String(n).padStart(2, '0')
}

/** 本地时间戳 YYYY-MM-DDTHH:mm（不用 toISOString，避免时区把日期推前一天） */
export function localStamp(d: Date): string {
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`
}

export function parseLocalStamp(stamp: string): Date | null {
  const m = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})$/.exec(stamp || '')
  if (!m) return null
  const d = new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]), Number(m[4]), Number(m[5]), 0, 0)
  return Number.isNaN(d.getTime()) ? null : d
}

/** 把 YYYY-MM-DD + HH:MM 组合成本地 Date */
export function atLocal(date: string, time: string = FALLBACK_TIME): Date | null {
  const day = /^(\d{4})-(\d{2})-(\d{2})$/.exec(date || '')
  const clock = /^(\d{1,2}):(\d{2})$/.exec(time || '')
  if (!day) return null
  const hh = clock ? Number(clock[1]) : Number(FALLBACK_TIME.split(':')[0])
  const mm = clock ? Number(clock[2]) : Number(FALLBACK_TIME.split(':')[1])
  if (hh > 23 || mm > 59) return null
  return new Date(Number(day[1]), Number(day[2]) - 1, Number(day[3]), hh, mm, 0, 0)
}

/** 按提醒时机算出本地提醒时刻；返回 null 表示不提醒 */
export function remindAtOf(
  date: string,
  time: string | null,
  remind: RemindKind,
  custom?: string | null,
): string | null {
  if (remind === 'none') return null
  if (remind === 'custom') {
    return custom && parseLocalStamp(custom) ? custom : null
  }
  const base = atLocal(date, time ?? FALLBACK_TIME)
  if (!base) return null
  if (remind === 'same-day') {
    // 统一早上 9 点提醒，避免半夜响
    return localStamp(new Date(base.getFullYear(), base.getMonth(), base.getDate(), 9, 0))
  }
  const delta = remind === '1h' ? 60 * 60 * 1000 : 24 * 60 * 60 * 1000
  return localStamp(new Date(base.getTime() - delta))
}

// ---------------- 存储 ----------------

export function readTodos(): Todo[] {
  try {
    const raw = localStorage.getItem(TODO_KEY)
    if (!raw) return []
    const parsed: unknown = JSON.parse(raw)
    if (!Array.isArray(parsed)) return []
    return parsed.filter(
      (t): t is Todo =>
        !!t &&
        typeof (t as Todo).id === 'string' &&
        typeof (t as Todo).title === 'string' &&
        typeof (t as Todo).date === 'string',
    )
  } catch {
    return []
  }
}

export function writeTodos(list: Todo[]): void {
  try {
    localStorage.setItem(TODO_KEY, JSON.stringify(list))
  } catch {
    // 存储写满或被禁用时静默失败，不影响页面使用
  }
}

export function makeId(): string {
  const c = globalThis.crypto as Crypto | undefined
  if (c && typeof c.randomUUID === 'function') return c.randomUUID()
  return `t${Date.now()}${Math.random().toString(16).slice(2, 8)}`
}

// ---------------- 增删改 ----------------

export function createTodo(draft: TodoDraft): Todo {
  return {
    id: makeId(),
    title: draft.title.trim(),
    date: draft.date,
    time: draft.time || null,
    note: (draft.note || '').trim(),
    done: false,
    remind: draft.remind,
    remindAt: remindAtOf(draft.date, draft.time, draft.remind, draft.remindAt),
    createdAt: new Date().toISOString(),
    noticeId: draft.noticeId,
  }
}

/** 编辑后重算提醒时刻（时间或提醒方式变了，remindAt 必须跟着变） */
export function applyDraft(todo: Todo, draft: TodoDraft): Todo {
  return {
    ...todo,
    title: draft.title.trim(),
    date: draft.date,
    time: draft.time || null,
    note: (draft.note || '').trim(),
    remind: draft.remind,
    remindAt: remindAtOf(draft.date, draft.time, draft.remind, draft.remindAt),
    noticeId: draft.noticeId ?? todo.noticeId,
  }
}

// ---------------- 查询 ----------------

/** 按日期升序、同天按时间升序，无时间的排当天最后（用户日程通常有钟点） */
export function sortTodos(list: Todo[]): Todo[] {
  return list
    .slice()
    .sort((a, b) => {
      if (a.date !== b.date) return a.date < b.date ? -1 : 1
      const ta = a.time ?? '99:99'
      const tb = b.time ?? '99:99'
      if (ta !== tb) return ta < tb ? -1 : 1
      return a.title.localeCompare(b.title, 'zh-CN')
    })
}

export function todosInRange(list: Todo[], start: string, end: string): Todo[] {
  return list.filter((t) => t.date >= start && t.date <= end)
}

export function todosOnDate(list: Todo[], iso: string): Todo[] {
  return list.filter((t) => t.date === iso)
}

/** 逾期未完成：日期早于今天，且还没勾掉 */
export function overdueTodos(list: Todo[], todayISO: string): Todo[] {
  return list.filter((t) => !t.done && t.date < todayISO)
}

// ---------------- 与周视图合并 ----------------

/** 待办转成日历事件，和通知事件同构，交给同一套分桶与排序 */
export function toCalendarEvents(list: Todo[]): CalendarEvent[] {
  return list.map((t) => ({
    date: t.date,
    notice_id: 0,
    todo_id: t.id,
    title: t.title,
    category: '我的待办',
    source_name: '我的待办',
    kind: 'todo' as const,
    time: t.time,
    label: t.done ? '已完成' : '待办',
    done: t.done,
  }))
}

// ---------------- 导出 .ics ----------------

function icsEscape(text: string): string {
  return (text || '')
    .replace(/\\/g, '\\\\')
    .replace(/;/g, '\\;')
    .replace(/,/g, '\\,')
    .replace(/\r?\n/g, '\\n')
}

/** 本地日期时间 → ICS 基本格式 20261205T093000 */
function icsLocalDateTime(date: string, time: string): string | null {
  const d = atLocal(date, time)
  if (!d) return null
  return `${d.getFullYear()}${pad(d.getMonth() + 1)}${pad(d.getDate())}T${pad(d.getHours())}${pad(d.getMinutes())}00`
}

/** UTC 时间 → ICS 格式，用于 DTSTAMP 与整日事件的绝对提醒 */
function icsUtc(d: Date): string {
  return (
    `${d.getUTCFullYear()}${pad(d.getUTCMonth() + 1)}${pad(d.getUTCDate())}T` +
    `${pad(d.getUTCHours())}${pad(d.getUTCMinutes())}${pad(d.getUTCSeconds())}Z`
  )
}

function eventUid(e: CalendarEvent): string {
  if (e.kind === 'todo' && e.todo_id) return `todo-${e.todo_id}@zhigeng`
  return `notice-${e.notice_id}-${e.date}-${e.kind}@zhigeng`
}

/**
 * 把一周的事件导成 .ics：导入手机系统日历后由系统负责提醒，
 * 这是「关掉网页也能被提醒」唯一可靠的路径。
 */
export function buildIcs(events: CalendarEvent[], calendarName = '知更 AI · 我的本周'): string {
  const stamp = icsUtc(new Date())
  const lines: string[] = [
    'BEGIN:VCALENDAR',
    'VERSION:2.0',
    'PRODID:-//ZhiGeng AI//Week Calendar//CN',
    'CALSCALE:GREGORIAN',
    'METHOD:PUBLISH',
    `X-WR-CALNAME:${icsEscape(calendarName)}`,
  ]

  for (const e of events) {
    lines.push('BEGIN:VEVENT')
    lines.push(`UID:${eventUid(e)}`)
    lines.push(`DTSTAMP:${stamp}`)

    const timed = e.time && /^\d{2}:\d{2}$/.test(e.time)
    const start = timed ? icsLocalDateTime(e.date, e.time as string) : null
    if (start) {
      lines.push(`DTSTART:${start}`)
      const end = atLocal(e.date, e.time as string)
      if (end) {
        end.setMinutes(end.getMinutes() + 60)
        lines.push(`DTEND:${icsUtcLocal(end)}`)
      }
    } else {
      // 没有具体时间的事件按整日事件处理，不臆造钟点
      lines.push(`DTSTART;VALUE=DATE:${e.date.replace(/-/g, '')}`)
    }

    lines.push(`SUMMARY:${icsEscape(`${e.label}：${e.title}`)}`)
    const desc = e.kind === 'todo' ? '我的待办（知更 AI 日历）' : `${e.category} · 来源：${e.source_name}`
    lines.push(`DESCRIPTION:${icsEscape(desc)}`)
    lines.push(`CATEGORIES:${icsEscape(e.category)}`)

    if (timed) {
      lines.push('BEGIN:VALARM', 'TRIGGER:-PT30M', 'ACTION:DISPLAY', 'DESCRIPTION:提醒', 'END:VALARM')
    } else {
      // 整日事件的提醒固定在当地 09:00，写成绝对时间避免各客户端解释不一致
      const at9 = atLocal(e.date, '09:00')
      if (at9) {
        lines.push(
          'BEGIN:VALARM',
          `TRIGGER;VALUE=DATE-TIME:${icsUtc(at9)}`,
          'ACTION:DISPLAY',
          'DESCRIPTION:提醒',
          'END:VALARM',
        )
      }
    }
    lines.push('END:VEVENT')
  }

  lines.push('END:VCALENDAR')
  return `${lines.join('\r\n')}\r\n`
}

/** 与 icsLocalDateTime 同格式，但入参是 Date */
function icsUtcLocal(d: Date): string {
  return `${d.getFullYear()}${pad(d.getMonth() + 1)}${pad(d.getDate())}T${pad(d.getHours())}${pad(d.getMinutes())}00`
}

export function icsFileName(weekStart: string): string {
  return `zhigeng-week-${weekStart}.ics`
}
