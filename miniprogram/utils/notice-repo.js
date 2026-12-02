/**
 * 通知数据层：所有读写都经过这里，页面不直接碰 cloud.database。
 * 表 notices 只有 SELECT 策略，客户端改不了内容——采集与更新在数据库侧完成。
 */
const { cloud } = require('./cloud')
const { formatDate, deadlineInfo } = require('./format')

const TABLE = 'notices'
const LIST_COLUMNS = 'notice_no,title,category,source_name,published_at,deadline_date,deadline_time,summary'

/** 真机上请求可能既不成功也不报错，加超时兜底，避免页面一直停在「正在读取」 */
const TIMEOUT_MS = 12000

function withTimeout(task, label) {
    return Promise.race([
        Promise.resolve(task),
        new Promise((_, reject) => {
            setTimeout(() => reject(new Error(label || '请求超时')), TIMEOUT_MS)
        }),
    ])
}

/** 把最常见的真机失败翻译成人能看懂的原因 */
function describeError(err) {
    const msg = (err && (err.message || err.errMsg)) || ''
    if (/url not in domain list|not in domain|domain list/i.test(msg)) {
        return '域名未加入白名单：需在小程序后台把 mp-api.app.workbuddy.host 加进 request 合法域名'
    }
    if (/timeout|超时/i.test(msg)) {
        return '请求超时，可能是手机网络到云端不通'
    }
    if (/network|ERR_|fail/i.test(msg)) {
        return '网络请求失败：' + msg
    }
    return msg || '未知错误'
}

/** 十四类之外的兜底分组，顺序即首页筛选条的顺序 */
const CATEGORIES = ['全部', '竞赛', '活动', '公示', '招投标', '考试安排', '选课成绩']

function toNotice(row) {
    const deadline = deadlineInfo(row.deadline_date, row.deadline_time)
    return {
        id: row.notice_no,
        title: row.title,
        category: row.category,
        source: row.source_name || '',
        summary: row.summary || '',
        publishedAt: row.published_at,
        publishedText: formatDate(row.published_at),
        deadlineDate: row.deadline_date,
        deadlineTime: row.deadline_time,
        deadlineText: deadline.text,
        deadlineState: deadline.state,
        hasDeadline: !!row.deadline_date,
    }
}

function toDetail(row) {
    const base = toNotice(row)
    return Object.assign(base, {
        bodyText: row.body_text || '',
        audience: row.audience || [],
        originalUrl: row.original_url || '',
    })
}

/**
 * 列表查询。
 * @param {{category?: string, keyword?: string, sort?: 'latest'|'deadline', page?: number, pageSize?: number}} options
 * @returns {Promise<{list: Array, total: number, error: string}>}
 */
async function fetchNotices(options) {
    const opt = options || {}
    const page = opt.page || 0
    const pageSize = opt.pageSize || 20
    const from = page * pageSize

    try {
        let query = cloud.database.from(TABLE).select(LIST_COLUMNS, { count: 'exact' })

        if (opt.category && opt.category !== '全部') {
            query = query.eq('category', opt.category)
        }
        if (opt.keyword) {
            const kw = String(opt.keyword).replace(/[%,()]/g, '')
            if (kw) query = query.or('title.ilike.%' + kw + '%,summary.ilike.%' + kw + '%')
        }

        if (opt.sort === 'deadline') {
            // 只排有截止日期的，没写日期的不参与「快截止」
            query = query.not('deadline_date', 'is', null).order('deadline_date', { ascending: true })
        } else {
            query = query.order('published_at', { ascending: false })
        }

        const { data, count, error } = await withTimeout(query.range(from, from + pageSize - 1), '查询通知超时')
        if (error) {
            return { list: [], total: 0, error: describeError(error) || '云端查询失败' }
        }
        return { list: (data || []).map(toNotice), total: count || 0, error: '' }
    } catch (err) {
        return { list: [], total: 0, error: describeError(err) }
    }
}

/**
 * 某一天的通知（日历用）：截止在这天，或在这天发布。
 */
async function fetchByDay(dateISO) {
    try {
        const deadlineQuery = cloud.database
            .from(TABLE)
            .select(LIST_COLUMNS)
            .eq('deadline_date', dateISO)
        const publishQuery = cloud.database
            .from(TABLE)
            .select(LIST_COLUMNS)
            .eq('published_at', dateISO)

        const [byDeadline, byPublish] = await withTimeout(
            Promise.all([deadlineQuery, publishQuery]),
            '查询当日日程超时'
        )
        if (byDeadline.error) return { list: [], error: describeError(byDeadline.error) }
        if (byPublish.error) return { list: [], error: describeError(byPublish.error) }

        const seen = {}
        const list = []
        ;(byDeadline.data || []).concat(byPublish.data || []).forEach((row) => {
            if (seen[row.notice_no]) return
            seen[row.notice_no] = true
            const item = toNotice(row)
            item.reason = row.deadline_date === dateISO ? 'deadline' : 'publish'
            list.push(item)
        })
        return { list, error: '' }
    } catch (err) {
        return { list: [], error: describeError(err) }
    }
}

/**
 * 一周的通知：按日期批量取截止日，避免 7 次往返。
 * @param {string} startISO 周一
 * @param {string} endISO 周日
 */
async function fetchByRange(startISO, endISO) {
    try {
        const { data, error } = await withTimeout(
            cloud.database
                .from(TABLE)
                .select(LIST_COLUMNS)
                .gte('deadline_date', startISO)
                .lte('deadline_date', endISO)
                .order('deadline_date', { ascending: true }),
            '查询本周日程超时'
        )
        if (error) return { list: [], error: describeError(error) || '云端查询失败' }
        return { list: (data || []).map(toNotice), error: '' }
    } catch (err) {
        return { list: [], error: describeError(err) }
    }
}

async function fetchDetail(noticeNo) {
    try {
        const { data, error } = await withTimeout(
            cloud.database.from(TABLE).select('*').eq('notice_no', noticeNo).maybeSingle(),
            '查询详情超时'
        )
        if (error) return { notice: null, error: describeError(error) || '加载失败' }
        if (!data) return { notice: null, error: '这条通知已经不在库里了' }
        return { notice: toDetail(data), error: '' }
    } catch (err) {
        return { notice: null, error: describeError(err) }
    }
}

/** 首页顶部小统计 */
async function fetchStats() {
    try {
        const { count, error } = await withTimeout(
            cloud.database.from(TABLE).select('notice_no', { count: 'exact', head: true }),
            '查询统计超时'
        )
        if (error) return { total: 0, error: describeError(error) }
        return { total: count || 0, error: '' }
    } catch (err) {
        return { total: 0, error: describeError(err) }
    }
}

/** 所有来源（去重），订阅设置页用来列出「不同平台」 */
async function fetchSources() {
    try {
        const { data, error } = await withTimeout(
            cloud.database.from(TABLE).select('source_name').range(0, 999),
            '查询来源超时'
        )
        if (error) return { list: [], error: describeError(error) }
        const map = {}
        ;(data || []).forEach((r) => {
            const s = (r.source_name || '').trim()
            if (s) map[s] = (map[s] || 0) + 1
        })
        const list = Object.keys(map)
            .sort((a, b) => a.localeCompare(b, 'zh-CN'))
            .map((name) => ({ name, count: map[name] }))
        return { list, error: '' }
    } catch (err) {
        return { list: [], error: describeError(err) }
    }
}

/**
 * 未读数：入库时间晚于 lastSeen 的通知条数。
 * @param {string} lastSeen 上次读到的 UTC ISO 时间
 * @param {string[]} muted 取消订阅的来源，空表示不限来源
 * @param {string[]} keywords 手动添加的关注词；非空时只统计命中标题或摘要的
 */
async function countUnread(lastSeen, muted, keywords) {
    try {
        let query = cloud.database.from(TABLE).select('notice_no', { count: 'exact', head: true })
        if (lastSeen) query = query.gt('created_at', lastSeen)
        if (muted && muted.length) query = query.notIn('source_name', muted)
        if (keywords && keywords.length) {
            const pattern = keywords
                .map((k) => 'title.ilike.%' + k + '%,summary.ilike.%' + k + '%')
                .join(',')
            query = query.or(pattern)
        }
        const { count, error } = await withTimeout(query, '统计未读超时')
        if (error) return { count: 0, error: describeError(error) }
        return { count: count || 0, error: '' }
    } catch (err) {
        return { count: 0, error: describeError(err) }
    }
}

module.exports = {
    CATEGORIES,
    fetchNotices,
    fetchByDay,
    fetchByRange,
    fetchDetail,
    fetchSources,
    countUnread,
    fetchStats,
    toNotice,
}
