/**
 * 待办的共享状态与提醒调度。
 *
 * 提醒的诚实边界：浏览器通知只在页面打开时有效（没有 Service Worker + 推送服务，
 * 关掉标签页就不会响）。要「关掉网页也提醒」，用日历里的「导出到系统日历」。
 */
import { computed, ref, onScopeDispose } from 'vue'
import type { Todo, TodoDraft } from '@/types/todo'
import {
  BANNER_MUTED_KEY,
  NOTIFIED_KEY,
  readTodos,
  writeTodos,
  createTodo,
  applyDraft,
  sortTodos,
  todosOnDate,
  overdueTodos,
  parseLocalStamp,
  localStamp,
} from '@/utils/todos'
import { toISODate } from '@/utils/weekGrid'

/** 模块级共享：日历页与横幅读同一份数据，改完立即同步 */
const todos = ref<Todo[]>(readTodos())

function persist(): void {
  writeTodos(todos.value)
}

export function useTodos() {
  function reload(): void {
    todos.value = readTodos()
  }

  function add(draft: TodoDraft): Todo {
    const todo = createTodo(draft)
    todos.value = sortTodos([...todos.value, todo])
    persist()
    return todo
  }

  function update(id: string, draft: TodoDraft): Todo | null {
    const idx = todos.value.findIndex((t) => t.id === id)
    if (idx < 0) return null
    const next = applyDraft(todos.value[idx], draft)
    todos.value = sortTodos([
      ...todos.value.slice(0, idx),
      next,
      ...todos.value.slice(idx + 1),
    ])
    persist()
    return next
  }

  function remove(id: string): void {
    todos.value = todos.value.filter((t) => t.id !== id)
    persist()
  }

  function toggleDone(id: string): void {
    todos.value = todos.value.map((t) => (t.id === id ? { ...t, done: !t.done } : t))
    persist()
  }

  return { todos, reload, add, update, remove, toggleDone }
}

// ---------------- 提醒 ----------------

const NOTIFY_WINDOW_MS = 5 * 60 * 1000

function readNotified(): Set<string> {
  try {
    const raw = localStorage.getItem(NOTIFIED_KEY)
    if (!raw) return new Set()
    const parsed: unknown = JSON.parse(raw)
    return Array.isArray(parsed) ? new Set(parsed.filter((x): x is string => typeof x === 'string')) : new Set()
  } catch {
    return new Set()
  }
}

function writeNotified(keys: Set<string>): void {
  try {
    // 只保留最近的 200 条，避免无限增长
    localStorage.setItem(NOTIFIED_KEY, JSON.stringify([...keys].slice(-200)))
  } catch {
    // 忽略存储异常
  }
}

function readMutedDate(): string {
  try {
    return localStorage.getItem(BANNER_MUTED_KEY) || ''
  } catch {
    return ''
  }
}

export function useTodoReminders() {
  const supported = typeof window !== 'undefined' && 'Notification' in window
  const permission = ref<NotificationPermission>(
    supported ? Notification.permission : 'denied',
  )
  const today = ref(toISODate(new Date()))

  const todayTodos = computed(() => todosOnDate(todos.value, today.value))
  const todayUndone = computed(() => todayTodos.value.filter((t) => !t.done))
  const overdue = computed(() => overdueTodos(todos.value, today.value))

  const mutedDate = ref<string>(readMutedDate())
  const muted = computed(() => mutedDate.value === today.value)

  /** 横幅：今天未完成 + 逾期未完成，都被关掉则不显示 */
  const bannerItems = computed(() => [...overdue.value, ...todayUndone.value])
  const bannerVisible = computed(() => bannerItems.value.length > 0 && !muted.value)

  function muteToday(): void {
    mutedDate.value = today.value
    try {
      localStorage.setItem(BANNER_MUTED_KEY, today.value)
    } catch {
      // 忽略存储异常
    }
  }

  async function enableNotifications(): Promise<boolean> {
    if (!supported) return false
    if (Notification.permission === 'granted') {
      permission.value = 'granted'
      return true
    }
    try {
      const result = await Notification.requestPermission()
      permission.value = result
      return result === 'granted'
    } catch {
      permission.value = 'denied'
      return false
    }
  }

  /** 到点且未提醒过的待办（已完成的一律不进队列） */
  function dueNow(now: Date = new Date()): Todo[] {
    const notified = readNotified()
    return todos.value.filter((t) => {
      if (t.done || !t.remindAt) return false
      if (notified.has(`${t.id}|${t.remindAt}`)) return false
      const at = parseLocalStamp(t.remindAt)
      if (!at) return false
      const diff = now.getTime() - at.getTime()
      return diff >= 0 && diff < NOTIFY_WINDOW_MS
    })
  }

  let timer: number | null = null
  let onVisible: (() => void) | null = null

  function check(): void {
    const due = dueNow()
    if (due.length === 0) return
    const notified = readNotified()
    for (const t of due) {
      notified.add(`${t.id}|${t.remindAt}`)
      if (supported && permission.value === 'granted') {
        try {
          new Notification('待办提醒 · 知更 AI', {
            body: `${t.time ? `${t.time} ` : ''}${t.title}`,
            tag: t.id,
          })
        } catch {
          // 某些浏览器要求 Service Worker，失败就只留应用内提示
        }
      }
    }
    writeNotified(notified)
  }

  function start(): void {
    if (typeof window === 'undefined' || timer !== null) return
    today.value = toISODate(new Date())
    check()
    timer = window.setInterval(check, 60_000)
    // 切回标签页时补查：后台标签页的定时器可能被节流
    onVisible = () => {
      if (document.visibilityState === 'visible') {
        today.value = toISODate(new Date())
        check()
      }
    }
    document.addEventListener('visibilitychange', onVisible)
  }

  function stop(): void {
    if (timer !== null) {
      window.clearInterval(timer)
      timer = null
    }
    if (onVisible) {
      document.removeEventListener('visibilitychange', onVisible)
      onVisible = null
    }
  }

  onScopeDispose(stop)

  return {
    supported,
    permission,
    bannerItems,
    bannerVisible,
    muted,
    muteToday,
    enableNotifications,
    dueNow,
    check,
    start,
    stop,
    todayTodos,
    todayUndone,
    overdue,
  }
}
