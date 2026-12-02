/**
 * 收藏只存在本机（wx 本地存储），没有账号体系，换手机不同步。
 * 存的是标题快照，离线也能列出来；点进去再走云端详情。
 */
const KEY = 'zg_mini_favs'

function read() {
    try {
        const raw = wx.getStorageSync(KEY)
        return Array.isArray(raw) ? raw : []
    } catch (err) {
        return []
    }
}

function write(list) {
    try {
        wx.setStorageSync(KEY, list)
    } catch (err) {
        // 存储满了就静默失败，不阻塞主流程
    }
}

function list() {
    return read()
}

function has(id) {
    return read().some((item) => item.id === Number(id))
}

/**
 * 切换收藏。
 * @returns {boolean} 切换后是否已收藏
 */
function toggle(notice) {
    const id = Number(notice.id)
    const current = read()
    const exists = current.some((item) => item.id === id)
    if (exists) {
        write(current.filter((item) => item.id !== id))
        return false
    }
    write([
        {
            id,
            title: notice.title,
            category: notice.category,
            source: notice.source,
            deadlineText: notice.deadlineText,
            deadlineState: notice.deadlineState,
            publishedText: notice.publishedText,
        },
    ].concat(current))
    return true
}

function remove(id) {
    write(read().filter((item) => item.id !== Number(id)))
}

module.exports = { list, has, toggle, remove }
