/** 我的待办：自己加的日历事项，存在当前浏览器（无账户体系）。 */

/** 提醒时机：不提醒 / 当天 09:00 / 提前一小时 / 提前一天 / 自定义 */
export type RemindKind = 'none' | 'same-day' | '1h' | '1d' | 'custom'

export interface Todo {
  id: string
  title: string
  /** YYYY-MM-DD */
  date: string
  /** HH:MM，可空（整日待办） */
  time: string | null
  note: string
  done: boolean
  remind: RemindKind
  /** 计算后的本地提醒时刻 YYYY-MM-DDTHH:mm，null 表示不提醒 */
  remindAt: string | null
  createdAt: string
  /** 从某条通知「加入待办」时保留来源，便于回跳 */
  noticeId?: number
}

/** 新建/编辑时提交的字段 */
export interface TodoDraft {
  title: string
  date: string
  time: string | null
  note: string
  remind: RemindKind
  remindAt?: string | null
  noticeId?: number
}

export const REMIND_LABELS: Record<RemindKind, string> = {
  none: '不提醒',
  'same-day': '当天 09:00',
  '1h': '提前 1 小时',
  '1d': '提前 1 天',
  custom: '自定义时间',
}
