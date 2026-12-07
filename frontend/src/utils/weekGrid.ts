import type { CalendarEvent, WeekDay } from '@/types/calendar'

export const WEEKDAY_LABELS = ['周一', '周二', '周三', '周四', '周五', '周六', '周日']

/** 本地日期（不用 toISOString，避免时区把日期推前一天） */
export function toISODate(d: Date): string {
  const y = d.getFullYear()
  const m = `${d.getMonth() + 1}`.padStart(2, '0')
  const day = `${d.getDate()}`.padStart(2, '0')
  return `${y}-${m}-${day}`
}

function parseISO(iso: string): Date {
  const [y, m, d] = iso.split('-').map(Number)
  return new Date(y, (m ?? 1) - 1, d ?? 1)
}

/** 该日期所在周的周一（周一为一周起点） */
export function startOfWeek(date: Date = new Date()): Date {
  const d = new Date(date.getFullYear(), date.getMonth(), date.getDate())
  const offset = (d.getDay() + 6) % 7 // 周日=0 → 6
  d.setDate(d.getDate() - offset)
  return d
}

/** 相对本周偏移 n 周后的周一 */
export function shiftWeek(monday: Date, n: number): Date {
  const d = new Date(monday)
  d.setDate(d.getDate() + n * 7)
  return d
}

/** 生成一周 7 天，并把事件挂到对应日期上 */
export function buildWeekDays(
  monday: Date,
  events: CalendarEvent[],
  today: Date = new Date(),
): WeekDay[] {
  const todayISO = toISODate(today)
  const byDate = new Map<string, CalendarEvent[]>()
  for (const e of events) {
    if (!byDate.has(e.date)) byDate.set(e.date, [])
    byDate.get(e.date)!.push(e)
  }

  return WEEKDAY_LABELS.map((label, i) => {
    const d = new Date(monday)
    d.setDate(d.getDate() + i)
    const iso = toISODate(d)
    const list = (byDate.get(iso) ?? []).slice().sort(compareEvent)
    return {
      date: iso,
      weekday: label,
      dayNum: d.getDate(),
      isToday: iso === todayISO,
      isPast: iso < todayISO,
      events: list,
    }
  })
}

/** 同一天内：整日事件（无具体时间，如「截止」）在前，再按时间；同时间按 截止 → 待办 → 活动 */
const KIND_RANK: Record<CalendarEvent['kind'], number> = { deadline: 0, todo: 1, event: 2 }

function compareEvent(a: CalendarEvent, b: CalendarEvent): number {
  const ta = a.time ?? ''
  const tb = b.time ?? ''
  if (ta !== tb) return ta < tb ? -1 : 1
  if (a.kind !== b.kind) return KIND_RANK[a.kind] - KIND_RANK[b.kind]
  return a.title.localeCompare(b.title, 'zh-CN')
}

/** 周标题：11月24日 – 11月30日 */
export function weekRangeLabel(monday: Date): string {
  const sunday = new Date(monday)
  sunday.setDate(sunday.getDate() + 6)
  const fmt = (d: Date) => `${d.getMonth() + 1}月${d.getDate()}日`
  return `${fmt(monday)} – ${fmt(sunday)}`
}

/** 该日期所在年的第几周，用于「本周/下周」判定文案 */
export function isSameWeek(a: Date, b: Date): boolean {
  return toISODate(startOfWeek(a)) === toISODate(startOfWeek(b))
}

// ---------------- 月视图 ----------------

/** 该日期所在月的 1 号 */
export function startOfMonth(date: Date = new Date()): Date {
  return new Date(date.getFullYear(), date.getMonth(), 1)
}

/** 相对当前显示月偏移 n 个月（保持 1 号，避免 31 号溢出） */
export function shiftMonth(anchor: Date, n: number): Date {
  const d = startOfMonth(anchor)
  d.setMonth(d.getMonth() + n)
  return d
}

/** 月标题：2026年12月 */
export function monthLabel(anchor: Date): string {
  return `${anchor.getFullYear()}年${anchor.getMonth() + 1}月`
}

/** 覆盖该月的所有周（周一 ISO 列表），最多 6 周，用于批量拉数据 */
export function weeksCoveringMonth(anchor: Date): string[] {
  const first = startOfMonth(anchor)
  const last = new Date(anchor.getFullYear(), anchor.getMonth() + 1, 0)
  const out: string[] = []
  let cursor = startOfWeek(first)
  while (cursor <= last) {
    out.push(toISODate(cursor))
    cursor = shiftWeek(cursor, 1)
  }
  return out
}

/** 月视图里的一天：比周视图多一个「是否属于当前月」 */
export interface MonthDay extends WeekDay {
  inMonth: boolean
}

/** 生成 6×7 = 42 格，前后月补齐，保证格子数固定不跳动 */
export function buildMonthDays(
  anchor: Date,
  events: CalendarEvent[],
  today: Date = new Date(),
): MonthDay[] {
  const todayISO = toISODate(today)
  const first = startOfMonth(anchor)
  const gridStart = startOfWeek(first)
  const month = first.getMonth()

  const byDate = new Map<string, CalendarEvent[]>()
  for (const e of events) {
    if (!byDate.has(e.date)) byDate.set(e.date, [])
    byDate.get(e.date)!.push(e)
  }

  const cells: MonthDay[] = []
  for (let i = 0; i < 42; i += 1) {
    const d = new Date(gridStart)
    d.setDate(d.getDate() + i)
    const iso = toISODate(d)
    cells.push({
      date: iso,
      weekday: WEEKDAY_LABELS[i % 7],
      dayNum: d.getDate(),
      isToday: iso === todayISO,
      isPast: iso < todayISO,
      inMonth: d.getMonth() === month,
      events: (byDate.get(iso) ?? []).slice().sort(compareEvent),
    })
  }
  return cells
}

export { parseISO }
