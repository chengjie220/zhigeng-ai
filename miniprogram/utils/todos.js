/**
 * 待办的读写与时间计算，规则与网站端 frontend/src/utils/todos.ts 保持一致。
 *
 * 存储只用 wx storage：项目没有账户体系，换设备不同步是已知边界。
 * 提醒不走本地通知（小程序没有这个能力），而是写进手机系统日历，由系统负责响铃。
 */

const TODO_KEY = 'zhigeng_todos'

/** 没有具体时间的待办，按当天 09:00 算提醒基准 */
const FALLBACK_TIME = '09:00'

/** 提醒档位文案，与网站的「提前一天 / 提前一小时 / 当天早上 / 不提醒」对齐 */
const REMIND_OPTIONS = [
    { value: 'none', label: '不提醒' },
    { value: 'same-day', label: '当天早上 9:00' },
    { value: '1h', label: '提前 1 小时' },
    { value: '24h', label: '提前 1 天' },
]

function pad(n) {
    return String(n).padStart(2, '0')
}

/** 本地时间戳 YYYY-MM-DDTHH:mm（不用 toISOString，避免时区把日期推前一天） */
function localStamp(d) {
    return (
        d.getFullYear() + '-' + pad(d.getMonth() + 1) + '-' + pad(d.getDate()) +
        'T' + pad(d.getHours()) + ':' + pad(d.getMinutes())
    )
}

function parseLocalStamp(stamp) {
    const m = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})$/.exec(stamp || '')
    if (!m) return null
    const d = new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]), Number(m[4]), Number(m[5]), 0, 0)
    return isNaN(d.getTime()) ? null : d
}

/** 把 YYYY-MM-DD + HH:MM 组合成本地 Date */
function atLocal(date, time) {
    const day = /^(\d{4})-(\d{2})-(\d{2})$/.exec(date || '')
    const clock = /^(\d{1,2}):(\d{2})$/.exec(time || '')
    if (!day) return null
    const hh = clock ? Number(clock[1]) : Number(FALLBACK_TIME.split(':')[0])
    const mm = clock ? Number(clock[2]) : Number(FALLBACK_TIME.split(':')[1])
    if (hh > 23 || mm > 59) return null
    return new Date(Number(day[1]), Number(day[2]) - 1, Number(day[3]), hh, mm, 0, 0)
}

/** 按提醒时机算出本地提醒时刻；返回 null 表示不提醒 */
function remindAtOf(date, time, remind, custom) {
    if (remind === 'none') return null
    if (remind === 'custom') {
        return custom && parseLocalStamp(custom) ? custom : null
    }
    const base = atLocal(date, time || FALLBACK_TIME)
    if (!base) return null
    if (remind === 'same-day') {
        // 统一早上 9 点提醒，避免半夜响
        return localStamp(new Date(base.getFullYear(), base.getMonth(), base.getDate(), 9, 0))
    }
    const delta = remind === '1h' ? 60 * 60 * 1000 : 24 * 60 * 60 * 1000
    return localStamp(new Date(base.getTime() - delta))
}

// ---------------- 存储 ----------------

function readTodos() {
    try {
        const raw = wx.getStorageSync(TODO_KEY)
        if (!raw) return []
        const parsed = typeof raw === 'string' ? JSON.parse(raw) : raw
        if (!Array.isArray(parsed)) return []
        return parsed.filter(
            (t) => t && typeof t.id === 'string' && typeof t.title === 'string' && typeof t.date === 'string'
        )
    } catch (e) {
        return []
    }
}

function writeTodos(list) {
    try {
        wx.setStorageSync(TODO_KEY, list)
    } catch (e) {
        // 存储写满时静默失败，不影响页面
    }
}

function makeId() {
    return 't' + Date.now() + Math.random().toString(16).slice(2, 8)
}

// ---------------- 增删改 ----------------

function createTodo(draft) {
    return {
        id: makeId(),
        title: (draft.title || '').trim(),
        date: draft.date,
        time: draft.time || null,
        note: (draft.note || '').trim(),
        done: false,
        remind: draft.remind || 'same-day',
        remindAt: remindAtOf(draft.date, draft.time, draft.remind || 'same-day', draft.remindAt),
        createdAt: new Date().toISOString(),
        noticeId: draft.noticeId || null,
    }
}

/** 编辑后重算提醒时刻（时间或提醒方式变了，remindAt 必须跟着变） */
function applyDraft(todo, draft) {
    return Object.assign({}, todo, {
        title: (draft.title || '').trim(),
        date: draft.date,
        time: draft.time || null,
        note: (draft.note || '').trim(),
        remind: draft.remind || 'same-day',
        remindAt: remindAtOf(draft.date, draft.time, draft.remind || 'same-day', draft.remindAt),
        noticeId: draft.noticeId || todo.noticeId || null,
    })
}

function saveTodo(todo) {
    const list = readTodos()
    const idx = list.findIndex((t) => t.id === todo.id)
    if (idx >= 0) list[idx] = todo
    else list.push(todo)
    writeTodos(list)
    return todo
}

function removeTodo(id) {
    writeTodos(readTodos().filter((t) => t.id !== id))
}

function findTodo(id) {
    return readTodos().find((t) => t.id === id) || null
}

function toggleDone(id) {
    const list = readTodos()
    const t = list.find((x) => x.id === id)
    if (!t) return null
    t.done = !t.done
    writeTodos(list)
    return t
}

// ---------------- 查询 ----------------

/** 按日期升序、同天按时间升序，无时间的排当天最后 */
function sortTodos(list) {
    return list.slice().sort((a, b) => {
        if (a.date !== b.date) return a.date < b.date ? -1 : 1
        const ta = a.time || '99:99'
        const tb = b.time || '99:99'
        if (ta !== tb) return ta < tb ? -1 : 1
        return String(a.title).localeCompare(String(b.title), 'zh-CN')
    })
}

function todosInRange(list, start, end) {
    return list.filter((t) => t.date >= start && t.date <= end)
}

function todosOnDate(list, iso) {
    return list.filter((t) => t.date === iso)
}

/** 逾期未完成：日期早于今天，且还没勾掉 */
function overdueTodos(list, todayISO) {
    return list.filter((t) => !t.done && t.date < todayISO)
}

/** 待办转成日历事件，和通知事件同构，交给同一套分桶排序 */
function toCalendarEvents(list) {
    return list.map((t) => ({
        date: t.date,
        noticeId: 0,
        todoId: t.id,
        title: t.title,
        category: '我的待办',
        source: '我的待办',
        kind: 'todo',
        time: t.time,
        label: t.done ? '已完成' : '待办',
        done: t.done,
        doneText: t.done ? '已完成' : '待办',
    }))
}

// ---------------- 写入手机系统日历（唯一的可靠提醒方式） ----------------

/**
 * 把一条待办写进手机系统日历。系统日历会在指定时刻弹通知，
 * 关掉微信也能响——这是小程序能做到的最接近「提醒」的能力。
 *
 * @returns Promise<{ok: boolean, msg?: string}>
 */
function addToPhoneCalendar(todo) {
    return new Promise((resolve) => {
        const start = atLocal(todo.date, todo.time || FALLBACK_TIME)
        if (!start) return resolve({ ok: false, msg: '日期不合法' })

        const startSec = Math.floor(start.getTime() / 1000)
        const endSec = startSec + 3600

        let alarm = true
        let alarmOffset = 0
        if (todo.remind === 'none') {
            alarm = false
        } else if (todo.remind === '1h') {
            alarmOffset = 3600
        } else if (todo.remind === '24h') {
            alarmOffset = 86400
        } else if (todo.remind === 'same-day') {
            // 当天早上 9 点提醒：换算成相对开始时间的提前量
            const nine = new Date(start.getFullYear(), start.getMonth(), start.getDate(), 9, 0)
            const diff = Math.floor((start.getTime() - nine.getTime()) / 1000)
            alarmOffset = diff > 0 ? diff : 0
        }

        wx.addPhoneCalendar({
            title: todo.title,
            startTime: startSec,
            endTime: endSec,
            alarm,
            alarmOffset,
            description: todo.note || '知更 AI · 我的待办',
            success: () => resolve({ ok: true }),
            fail: (err) => resolve({ ok: false, msg: (err && err.errMsg) || '写入日历失败' }),
        })
    })
}

/** 整周批量写入，逐条串行，失败的收集起来 */
async function addWeekToPhoneCalendar(events) {
    let ok = 0
    let fail = 0
    for (const e of events) {
        const res = await addToPhoneCalendar({
            title: e.label ? e.label + '：' + e.title : e.title,
            date: e.date,
            time: e.time,
            remind: 'same-day',
            note: e.source ? '来源：' + e.source : '知更 AI 日历',
        })
        if (res.ok) ok += 1
        else fail += 1
    }
    return { ok, fail }
}

module.exports = {
    TODO_KEY,
    REMIND_OPTIONS,
    FALLBACK_TIME,
    atLocal,
    localStamp,
    parseLocalStamp,
    remindAtOf,
    readTodos,
    writeTodos,
    makeId,
    createTodo,
    applyDraft,
    saveTodo,
    removeTodo,
    findTodo,
    toggleDone,
    sortTodos,
    todosInRange,
    todosOnDate,
    overdueTodos,
    toCalendarEvents,
    addToPhoneCalendar,
    addWeekToPhoneCalendar,
}
