/**
 * 通知数据层：所有读写都经过这里，页面不直接碰 cloud.database。
 * 表 notices 只有 SELECT 策略，客户端改不了内容——采集与更新在数据库侧完成。
 */
const { cloud } = require('./cloud')
const { formatDate, deadlineInfo, todayISO, shiftISO } = require('./format')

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

/* 类别不再写死：首页分类条由 fetchCategories 从数据推导，新增来源后自动变长 */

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
 * 列表的三段取数。
 *
 * 背景：库里长期存在大量已截止通知，按发布时间排会把它们混在首屏，
 * 让人以为「全是过期的」。所以拆成三段：
 *   active   —— 没写截止，或截止日 >= 今天；按发布时间倒序（主序列）
 *   expired  —— 截止日在 [今天-6, 今天) 之间；沉底展示，按截止日倒序
 *   早于「今天-6」的一律不取，等于截止一周后自动收起（数据还在库里，日历仍可回看）
 *   upcoming —— 「快截止」用：只取今天及以后有截止日的，按截止日升序
 * 三段互斥，条数相加即用户能看到的全部。
 */
const EXPIRED_KEEP_DAYS = 7

function activeCutoff(today) {
    return shiftISO(today || todayISO(), -(EXPIRED_KEEP_DAYS - 1))
}

/** 清掉会破坏 PostgREST 过滤语法的字符 */
function cleanTerm(raw) {
    if (!raw) return ''
    return String(raw).replace(/[%,()*]/g, '').trim().slice(0, 24)
}

/** 多词拆成数组：空格/全角空格/逗号/顿号分隔，去重，最多 4 个 */
function splitTerms(raw) {
    if (!raw) return []
    const out = []
    String(raw)
        .split(/[\s\u3000,，、+]+/)
        .forEach((piece) => {
            const t = cleanTerm(piece)
            if (t && out.indexOf(t) < 0 && out.length < 4) out.push(t)
        })
    return out
}

/** 一个词在标题/摘要/正文任一命中 */
function termExpr(term) {
    return (
        'or(title.ilike.%' + term + '%,summary.ilike.%' + term + '%,body_text.ilike.%' + term + '%)'
    )
}

/** 分类 / 关键词这些共用筛选条件 */
function baseQuery(opt) {
    let query = cloud.database.from(TABLE).select(LIST_COLUMNS, { count: 'exact' })
    const cat = opt.category
    // 自定义标签不是真类别，只按关键词匹配，所以不参与 category 过滤
    const isTag = typeof cat === 'string' && cat.indexOf('tag:') === 0
    const isAll = !cat || isTag || cat === '全部' || cat === '__all__' || cat === '__focus__'
    if (!isAll) {
        query = query.eq('category', cat)
    } else if (opt.categories && opt.categories.length) {
        // 「关注」视图：一次把关注的多类都取回来
        query = query.in('category', opt.categories)
    }
    // 关键词与标签同时存在时是 AND：标签视图里再搜「报名」，要的是交集而不是并集。
    // PostgREST 里两次 or() 会互相覆盖（实测返回 0 条），所以必须一次表达：
    // 单词 → or(...)；多词 → or(and(or(...),or(...)))。
    const terms = splitTerms(opt.keyword).concat(splitTerms(opt.tag))
    if (terms.length === 1) {
        query = query.or(termExpr(terms[0]))
    } else if (terms.length > 1) {
        query = query.or('and(' + terms.map(termExpr).join(',') + ')')
    }
    // 取消了订阅的来源不进首页，和网站「首页只展示已订阅来源」一致
    if (opt.muted && opt.muted.length) {
        query = query.notIn('source_name', opt.muted)
    }
    return query
}

/** 数据里真实存在的类别及条数：分类条和类别面板都由它推导，新增来源后自动变长 */
async function fetchCategories(muted) {
    try {
        let query = cloud.database.from(TABLE).select('category')
        if (muted && muted.length) query = query.notIn('source_name', muted)
        const { data, error } = await withTimeout(query.range(0, 999), '查询类别超时')
        if (error) return { list: [], error: describeError(error) }
        const map = {}
        ;(data || []).forEach((r) => {
            const name = (r.category || '').trim()
            if (name) map[name] = (map[name] || 0) + 1
        })
        const list = Object.keys(map).map((name) => ({ name, count: map[name] }))
        return { list, error: '' }
    } catch (err) {
        return { list: [], error: describeError(err) }
    }
}

function unpack(res, label) {
    if (res.error) return { list: [], total: 0, error: describeError(res.error) || label + '失败' }
    return { list: (res.data || []).map(toNotice), total: res.count || 0, error: '' }
}

/** 主序列：未截止 + 未写明截止 */
async function fetchActive(options) {
    const opt = options || {}
    const page = opt.page || 0
    const pageSize = opt.pageSize || 20
    const from = page * pageSize
    const today = opt.today || todayISO()
    try {
        let query = baseQuery(opt)
        // 搜索时不叠加截止条件：PostgREST 里两次 or() 会互相覆盖（实测返回 0 条），
        // 而且和网站一致——搜索是主动找东西，半年前的「挑战杯」也该搜得到。
        if (!opt.keyword && !opt.tag) {
            query = query.or('deadline_date.is.null,deadline_date.gte.' + today)
        }
        query = query.order('published_at', { ascending: false })
        const res = await withTimeout(query.range(from, from + pageSize - 1), '查询通知超时')
        return unpack(res, '查询通知')
    } catch (err) {
        return { list: [], total: 0, error: describeError(err) }
    }
}

/** 沉底区：刚过期一周内的，按截止日倒序（刚过期的在前） */
async function fetchExpired(options) {
    const opt = options || {}
    const limit = opt.limit || 30
    const today = opt.today || todayISO()
    try {
        const query = baseQuery(opt)
            .gte('deadline_date', activeCutoff(today))
            .lt('deadline_date', today)
            .order('deadline_date', { ascending: false })
        const res = await withTimeout(query.range(0, limit - 1), '查询已截止通知超时')
        return unpack(res, '查询已截止通知')
    } catch (err) {
        return { list: [], total: 0, error: describeError(err) }
    }
}

/** 快截止：只排还没截止的，没写日期的天然不参与 */
async function fetchUpcoming(options) {
    const opt = options || {}
    const page = opt.page || 0
    const pageSize = opt.pageSize || 20
    const from = page * pageSize
    const today = opt.today || todayISO()
    try {
        const query = baseQuery(opt)
            .gte('deadline_date', today)
            .order('deadline_date', { ascending: true })
        const res = await withTimeout(query.range(from, from + pageSize - 1), '查询快截止通知超时')
        return unpack(res, '查询快截止通知')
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
    EXPIRED_KEEP_DAYS,
    fetchCategories,
    fetchActive,
    fetchExpired,
    fetchUpcoming,
    fetchByDay,
    fetchByRange,
    fetchDetail,
    fetchSources,
    countUnread,
    fetchStats,
    toNotice,
}
