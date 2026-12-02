/** 周视图日历的数据结构（对应 GET /api/v1/calendar，另含本地待办） */

export type CalendarEventKind = 'deadline' | 'event' | 'todo'

export interface CalendarEvent {
  date: string
  /** 待办没有通知 id，固定为 0；判断用 kind / todo_id */
  notice_id: number
  /** 待办才有，点击时用于打开编辑而不是跳详情 */
  todo_id?: string
  title: string
  category: string
  source_name: string
  kind: CalendarEventKind
  time: string | null
  /** deadline → 「截止」；event → 「考试时间」等原文用词；todo → 「待办」/「已完成」 */
  label: string
  done?: boolean
}

export interface CalendarResp {
  start: string
  end: string
  events: CalendarEvent[]
  notice_count: number
  disclaimer: string
}

/** 周视图里的一天 */
export interface WeekDay {
  date: string
  weekday: string
  dayNum: number
  isToday: boolean
  isPast: boolean
  events: CalendarEvent[]
}
