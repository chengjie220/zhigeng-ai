/**
 * 本地「订阅」偏好与未读统计。
 *
 * 微信的订阅消息拿不到（一次性授权 + 类目限制 + 没有 AppSecret），
 * 所以这里做的是本地订阅：客户端自己算出有多少条没看，用提示条和 tab 角标告知。
 * 不涉及任何推送权限，也不上传偏好。
 *
 * 存的是「不订阅的来源」（muted），不是「订阅的来源」。
 * 这样默认就是全订阅，将来学校新增来源也会自动纳入，不需要用户再手动加一遍。
 */

const KEY_MUTED = 'zhigeng_sub_muted' // 被取消订阅的来源；空数组 = 全部订阅
const KEY_KEYWORDS = 'zhigeng_sub_keywords' // 手动添加的关注词
const KEY_LAST_SEEN = 'zhigeng_last_seen' // UTC ISO 字符串
const KEY_INITED = 'zhigeng_sub_inited' // 是否已初始化过，避免首次进来就满屏未读

/** 关注词最多留几个，防止把查询拼得过长 */
const MAX_KEYWORDS = 10
/** PostgREST 的 ilike 里这些字符有特殊含义，存之前先剔掉 */
function sanitizeKeyword(kw) {
    return String(kw || '')
        .replace(/[%,()]/g, '')
        .trim()
        .slice(0, 20)
}

function readKeywords() {
    try {
        const raw = wx.getStorageSync(KEY_KEYWORDS)
        if (!raw) return []
        const parsed = typeof raw === 'string' ? JSON.parse(raw) : raw
        return Array.isArray(parsed) ? parsed.filter((s) => typeof s === 'string' && s) : []
    } catch (e) {
        return []
    }
}

function writeKeywords(list) {
    try {
        wx.setStorageSync(KEY_KEYWORDS, Array.isArray(list) ? list : [])
    } catch (e) {
        // 存储失败不影响使用
    }
}

/** 返回 { list, added, reason } */
function addKeyword(kw) {
    const clean = sanitizeKeyword(kw)
    const list = readKeywords()
    if (!clean) return { list, added: false, reason: 'empty' }
    if (list.indexOf(clean) >= 0) return { list, added: false, reason: 'exists' }
    if (list.length >= MAX_KEYWORDS) return { list, added: false, reason: 'full' }
    const next = list.concat([clean])
    writeKeywords(next)
    return { list: next, added: true, reason: '' }
}

function removeKeyword(kw) {
    const next = readKeywords().filter((k) => k !== kw)
    writeKeywords(next)
    return next
}

function readMuted() {
    try {
        const raw = wx.getStorageSync(KEY_MUTED)
        if (!raw) return []
        const parsed = typeof raw === 'string' ? JSON.parse(raw) : raw
        return Array.isArray(parsed) ? parsed.filter((s) => typeof s === 'string' && s) : []
    } catch (e) {
        return []
    }
}

function writeMuted(list) {
    try {
        wx.setStorageSync(KEY_MUTED, Array.isArray(list) ? list : [])
    } catch (e) {
        // 存储失败不影响使用
    }
}

/** 没有取消任何来源 = 全订 */
function isAllSources() {
    return readMuted().length === 0
}

/** 来源是否在订阅范围内（默认是） */
function isSubscribed(source) {
    return readMuted().indexOf(source) < 0
}

function readLastSeen() {
    try {
        return wx.getStorageSync(KEY_LAST_SEEN) || ''
    } catch (e) {
        return ''
    }
}

/** 首次使用：把「已读到」设为现在，免得一进来就显示 65 条未读 */
function ensureInited() {
    try {
        if (wx.getStorageSync(KEY_INITED)) return
        wx.setStorageSync(KEY_INITED, 1)
        wx.setStorageSync(KEY_LAST_SEEN, new Date().toISOString())
    } catch (e) {
        // ignore
    }
}

/** 标记已读到当前时刻 */
function markSeen() {
    try {
        wx.setStorageSync(KEY_INITED, 1)
        wx.setStorageSync(KEY_LAST_SEEN, new Date().toISOString())
    } catch (e) {
        // ignore
    }
}

/** 把未读数写到 tab 上；0 表示清除角标 */
function applyBadge(count) {
    const n = Number(count) || 0
    if (n > 0) {
        wx.setTabBarBadge({
            index: 0,
            text: n > 99 ? '99+' : String(n),
            fail: () => {},
        })
    } else {
        wx.removeTabBarBadge({ index: 0, fail: () => {} })
    }
}

module.exports = {
    KEY_MUTED,
    KEY_KEYWORDS,
    MAX_KEYWORDS,
    readMuted,
    writeMuted,
    isAllSources,
    isSubscribed,
    readKeywords,
    writeKeywords,
    addKeyword,
    removeKeyword,
    sanitizeKeyword,
    readLastSeen,
    ensureInited,
    markSeen,
    applyBadge,
}
