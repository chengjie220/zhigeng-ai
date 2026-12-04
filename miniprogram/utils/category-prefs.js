/**
 * 类别偏好：本地记录「关注哪几类」，与网站 utils/categoryPrefs.ts 同一套语义。
 *
 * - 没存过 = 全部类别都看（旧行为，不打扰老用户）
 * - 只存类别名，不存配置：新网站带来的未知类别不会丢，统一归到「新发现」组
 * - 类别本身由云端数据推导（fetchCategories），所以新增来源后分类条自动变长
 */
const STORAGE_KEY = 'zhigeng_focus_cats'

/** 分组沿用网站那份约定，顺序即面板里的展示顺序 */
const GROUPS = [
    {
        key: '成长机会',
        desc: '可以报名参加',
        categories: ['竞赛', '创新创业', '升学就业', '就业指导', '实践', '活动', '讲座'],
    },
    { key: '人物故事', desc: '看看别人怎么走过来的', categories: ['人物风采'] },
    { key: '学业事务', desc: '必须按时办', categories: ['考试安排', '选课成绩', '学籍毕业', '党团事务'] },
    { key: '公告信息', desc: '知晓即可', categories: ['公示', '招投标', '奖惩处分'] },
]

const DISCOVERY = { key: '新发现', desc: '来自新网站，尚未归入上面几组', categories: [] }

const ORDER = GROUPS.reduce((acc, g) => acc.concat(g.categories), [])

function orderOf(name) {
    const i = ORDER.indexOf(name)
    return i < 0 ? ORDER.length + 1 : i
}

function groupOf(name) {
    for (const g of GROUPS) {
        if (g.categories.indexOf(name) >= 0) return g.key
    }
    return DISCOVERY.key
}

/** 读关注列表；没存过返回 null，调用方据此区分「从没设置」和「清空了」 */
function readFocus() {
    try {
        const raw = wx.getStorageSync(STORAGE_KEY)
        if (!raw) return null
        const parsed = typeof raw === 'string' ? JSON.parse(raw) : raw
        if (!Array.isArray(parsed)) return null
        const out = []
        parsed.forEach((k) => {
            const name = typeof k === 'string' ? k.trim() : ''
            if (name && out.indexOf(name) < 0) out.push(name)
        })
        return out
    } catch (e) {
        return null
    }
}

function writeFocus(names) {
    const out = []
    ;(names || []).forEach((k) => {
        const name = typeof k === 'string' ? k.trim() : ''
        if (name && out.indexOf(name) < 0) out.push(name)
    })
    try {
        wx.setStorageSync(STORAGE_KEY, out)
    } catch (e) {
        // 存储被禁用时静默降级：本次会话仍生效，下次打开回到「全部」
    }
    return out
}

/**
 * 把「全部类别 + 数量」整理成小浮层里的行。
 * 弹层很窄，不再画分组标题——顺序本身就按组排（成长机会 → 学业事务 → 公告信息 → 新发现）。
 * @param {{name: string, count: number}[]} all
 * @param {string[]} focused
 */
function buildFlat(all, focused) {
    const picked = focused || []
    return (all || [])
        .slice()
        .sort((a, b) => orderOf(a.name) - orderOf(b.name))
        .map((c) => ({
            name: c.name,
            count: c.count,
            checked: picked.indexOf(c.name) >= 0,
        }))
}

module.exports = {
    GROUPS,
    DISCOVERY,
    orderOf,
    groupOf,
    readFocus,
    writeFocus,
    buildFlat,
}
