/** 日期与截止状态：小程序不支持 new Date('2026-11-26') 的宽松解析，统一按字符串切分。 */

function parts(iso) {
    if (!iso) return null
    const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(iso))
    if (!m) return null
    return { year: Number(m[1]), month: Number(m[2]), day: Number(m[3]) }
}

function pad(n) {
    return n < 10 ? '0' + n : String(n)
}

/** 2026-11-26 → 11月26日；withYear 时带上年份 */
function formatDate(iso, withYear) {
    const p = parts(iso)
    if (!p) return ''
    const md = p.month + '月' + p.day + '日'
    return withYear ? p.year + '年' + md : md
}

/** 今天零点（本地时区） */
function todayStamp() {
    const now = new Date()
    return Date.UTC(now.getFullYear(), now.getMonth(), now.getDate())
}

function stampOf(iso) {
    const p = parts(iso)
    if (!p) return null
    return Date.UTC(p.year, p.month - 1, p.day)
}

const DAY = 86400000

/**
 * 截止状态。只按原文写明的日期判断，没有日期就是 unknown，不猜。
 * @returns {{state: string, text: string}}
 */
function deadlineInfo(iso, time) {
    const stamp = stampOf(iso)
    if (stamp === null) return { state: 'unknown', text: '未写明截止' }
    const diff = Math.round((stamp - todayStamp()) / DAY)
    const clock = time ? ' ' + time : ''
    if (diff < 0) return { state: 'expired', text: '已截止 · ' + formatDate(iso) + clock }
    if (diff === 0) return { state: 'today', text: '今天截止' + clock }
    if (diff === 1) return { state: 'soon', text: '明天截止' + clock }
    if (diff <= 7) return { state: 'soon', text: diff + ' 天后截止 · ' + formatDate(iso) + clock }
    return { state: 'normal', text: formatDate(iso) + clock + ' 截止' }
}

/** ISO 日期加减天数 → YYYY-MM-DD。用 UTC 算，绕开夏令时和设备时区差异 */
function shiftISO(iso, days) {
    const p = parts(iso)
    if (!p) return iso
    const d = new Date(Date.UTC(p.year, p.month - 1, p.day))
    d.setUTCDate(d.getUTCDate() + days)
    return d.getUTCFullYear() + '-' + pad(d.getUTCMonth() + 1) + '-' + pad(d.getUTCDate())
}

/** 今天日期串 YYYY-MM-DD，用作日历基准 */
function todayISO() {
    const now = new Date()
    return now.getFullYear() + '-' + pad(now.getMonth() + 1) + '-' + pad(now.getDate())
}

function isoOf(date) {
    return date.getFullYear() + '-' + pad(date.getMonth() + 1) + '-' + pad(date.getDate())
}

/** 本周一（周一为一周起点） */
function startOfWeek(date) {
    const d = new Date(date.getFullYear(), date.getMonth(), date.getDate())
    const weekday = (d.getDay() + 6) % 7
    d.setDate(d.getDate() - weekday)
    return d
}

function addDays(date, n) {
    const d = new Date(date.getFullYear(), date.getMonth(), date.getDate())
    d.setDate(d.getDate() + n)
    return d
}

const WEEKDAY = ['周一', '周二', '周三', '周四', '周五', '周六', '周日']

module.exports = {
    formatDate,
    deadlineInfo,
    todayISO,
    shiftISO,
    isoOf,
    startOfWeek,
    addDays,
    WEEKDAY,
    parts,
}
