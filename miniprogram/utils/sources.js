/**
 * 「添加其他网站」的申请通道。
 *
 * 小程序自己是抓不了网页的：跨域、域名白名单、没有解析环境，三条都挡着。
 * 所以这里只负责把用户填的网址写进云库的 source_requests 表，
 * 由每天定时跑的同步任务真正去调采集端接口添加来源。
 */
const { cloud } = require('./cloud')

const TABLE = 'source_requests'

function normalizeUrl(input) {
    const raw = String(input || '').trim()
    if (!raw) return { ok: false, reason: '网址不能为空', url: '' }
    let url = raw
    if (!/^https?:\/\//i.test(url)) {
        // 用户大概率只输入 www.xxx.edu.cn/... ，补上协议再校验
        url = 'https://' + url.replace(/^\/+/, '')
    }
    if (!/^https?:\/\/[^\s/]+/i.test(url)) {
        return { ok: false, reason: '网址格式不对，应形如 https://xxx.edu.cn/tzgg.htm', url: '' }
    }
    if (url.length > 500) return { ok: false, reason: '网址太长了', url: '' }
    return { ok: true, reason: '', url }
}

/** 提交一条申请；同一网址重复提交会被拦下 */
async function submitRequest(name, rawUrl) {
    const checked = normalizeUrl(rawUrl)
    if (!checked.ok) return { ok: false, reason: checked.reason }

    const cleanName = String(name || '').trim().slice(0, 60)
    if (!cleanName) return { ok: false, reason: '给它起个名字，比如「教务处」' }

    try {
        const { data: same } = await cloud.database
            .from(TABLE)
            .select('id,status')
            .eq('url', checked.url)
            .range(0, 0)
        if (same && same.length) {
            const st = same[0].status
            return {
                ok: false,
                reason: st === 'done' ? '这个网址已经加过了' : '这个网址已经提交过，正在等处理',
            }
        }

        const { error } = await cloud.database.from(TABLE).insert({
            name: cleanName,
            url: checked.url,
            status: 'pending',
        })
        if (error) return { ok: false, reason: error.message || '提交失败' }
        return { ok: true, reason: '' }
    } catch (e) {
        return { ok: false, reason: e.message || '网络异常' }
    }
}

/** 最近提交记录，用来给用户看处理结果 */
async function listRequests() {
    try {
        const { data, error } = await cloud.database
            .from(TABLE)
            .select('id,name,url,status,note,created_at')
            .order('created_at', { ascending: false })
            .range(0, 9)
        if (error) return { list: [], error: error.message }
        return { list: data || [], error: '' }
    } catch (e) {
        return { list: [], error: e.message }
    }
}

/** 状态转成人话 */
function statusText(status) {
    if (status === 'done') return '已接入'
    if (status === 'failed') return '没接上'
    return '排队中'
}

module.exports = {
    normalizeUrl,
    submitRequest,
    listRequests,
    statusText,
}
