/**
 * 自定义标签：用户自己加的词，按标题/摘要命中来筛，等价于「自建分类」。
 *
 * 与类别不同——类别是云端数据里真实存在的分类，加不了空的；
 * 标签是纯本机的展示层，选中时用 ilike 去匹配标题或摘要，这和网站的关键词搜索是同一套匹配。
 */
const STORAGE_KEY = 'zhigeng_custom_tags'
const MAX = 8
const MAX_LEN = 12

/** 去掉会破坏 PostgREST 过滤语法的字符，并把连续空白压成一个 */
function sanitize(raw) {
    const s = String(raw == null ? '' : raw)
        .replace(/[%,()]/g, ' ')
        .replace(/\s+/g, ' ')
        .trim()
    return s.slice(0, MAX_LEN)
}

function read() {
    try {
        const raw = wx.getStorageSync(STORAGE_KEY)
        const parsed = typeof raw === 'string' ? JSON.parse(raw || '[]') : raw
        if (!Array.isArray(parsed)) return []
        const out = []
        parsed.forEach((t) => {
            const name = sanitize(t)
            if (name && out.indexOf(name) < 0) out.push(name)
        })
        return out.slice(0, MAX)
    } catch (e) {
        return []
    }
}

function write(tags) {
    const out = []
    ;(tags || []).forEach((t) => {
        const name = sanitize(t)
        if (name && out.indexOf(name) < 0) out.push(name)
    })
    const limited = out.slice(0, MAX)
    try {
        wx.setStorageSync(STORAGE_KEY, limited)
    } catch (e) {
        // 存储被禁用时静默降级，本次会话内仍然可用
    }
    return limited
}

/**
 * @returns {{ok: boolean, tags: string[], error: string}}
 */
function add(raw) {
    const name = sanitize(raw)
    const tags = read()
    if (!name) return { ok: false, tags, error: '标签不能为空' }
    if (tags.indexOf(name) >= 0) return { ok: false, tags, error: '「' + name + '」已经加过了' }
    if (tags.length >= MAX) return { ok: false, tags, error: '最多 ' + MAX + ' 个标签，先删一个' }
    return { ok: true, tags: write(tags.concat([name])), error: '' }
}

function remove(raw) {
    const name = sanitize(raw)
    return write(read().filter((t) => t !== name))
}

module.exports = {
    MAX,
    MAX_LEN,
    sanitize,
    read,
    add,
    remove,
}
