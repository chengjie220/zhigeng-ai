/**
 * 处理小程序里提交的「添加其他网站」申请。
 *
 * 流程：读云库 source_requests 里 pending 的记录 → 调采集端 POST /api/v1/sources 加源
 *      → 只要有新增就触发一次 POST /api/v1/admin/sync 立刻采集 → 回写状态。
 *
 * 采集端是通用适配器（parser_key=generic）：抓列表页同域链接、标题不少于 8 字，
 * 再进详情页抽正文，所以填的必须是「通知列表页」而不是某篇通知的地址。
 *
 * 用法：
 *   node scripts/process-source-requests.js
 */
const { createWorkBuddyCloud } = require('@tencent-ai/workbuddy-cloud-sdk')

const SITE = 'https://zhigeng-ai.app.workbuddy.host'
const SHARECODE = 'PKKBDFBILY'

const cloud = createWorkBuddyCloud({
    endpoint: 'https://mp-api.app.workbuddy.host',
    publishableKey: 'wbpk_p4lltlY4rUt3troM3YJvdi_axCy8k8Ir44EptGRKKplnHTAmxpssaL9',
})

async function getCookie() {
    const res = await fetch(SITE + '/?sharecode=' + SHARECODE, { redirect: 'manual' })
    const raw = res.headers.getSetCookie ? res.headers.getSetCookie() : []
    const pairs = raw.map((c) => c.split(';')[0]).filter(Boolean)
    if (!pairs.length) throw new Error('没能拿到访问凭证，sharecode 可能已失效')
    return pairs.join('; ')
}

async function api(cookie, path, options) {
    const opt = options || {}
    const res = await fetch(SITE + path, {
        method: opt.method || 'GET',
        headers: Object.assign({ Cookie: cookie }, opt.body ? { 'Content-Type': 'application/json' } : {}),
        body: opt.body ? JSON.stringify(opt.body) : undefined,
        signal: AbortSignal.timeout(opt.timeout || 60000),
    })
    let data = null
    try {
        data = await res.json()
    } catch (e) {
        data = null
    }
    return { status: res.status, data }
}

async function mark(id, status, note) {
    const { error } = await cloud.database
        .from('source_requests')
        .update({ status, note: note || null, processed_at: new Date().toISOString() })
        .eq('id', id)
    if (error) console.log('   回写状态失败 #' + id + '：' + (error.message || ''))
}

;(async () => {
    console.log('1/4 获取访问凭证…')
    const cookie = await getCookie()

    console.log('2/4 读取待处理申请…')
    const { data: pending, error } = await cloud.database
        .from('source_requests')
        .select('id,name,url')
        .eq('status', 'pending')
        .order('created_at', { ascending: true })
        .range(0, 19)
    if (error) throw new Error('读取申请失败：' + (error.message || JSON.stringify(error)))
    if (!pending || !pending.length) {
        console.log('没有待处理的申请。')
        process.exit(0)
    }
    console.log('   待处理', pending.length, '条')

    console.log('3/4 逐条添加来源…')
    let added = 0
    for (const item of pending) {
        console.log('   → ' + item.name + ' ' + item.url)
        try {
            const res = await api(cookie, '/api/v1/sources', {
                method: 'POST',
                body: { name: item.name, url: item.url },
            })
            if (res.status === 201) {
                added += 1
                await mark(item.id, 'done', '已接入，正在采集')
                console.log('     ✓ 已添加来源')
            } else if (res.status === 409) {
                await mark(item.id, 'done', '这个网址之前就加过')
                console.log('     · 网址已存在，标记为已接入')
            } else {
                const detail = (res.data && (res.data.detail || res.data.message)) || ('HTTP ' + res.status)
                await mark(item.id, 'failed', String(detail).slice(0, 200))
                console.log('     ✗ ' + detail)
            }
        } catch (e) {
            await mark(item.id, 'failed', (e.message || '请求失败').slice(0, 200))
            console.log('     ✗ ' + e.message)
        }
    }

    if (!added) {
        console.log('4/4 没有新来源，跳过采集。')
        process.exit(0)
    }

    console.log('4/4 触发采集…')
    // 这个接口是同步执行的，跑满 5 个源通常超过网关 60 秒上限，
    // 所以收到 504 属于正常现象：请求已发出，后端会继续在后台采完。
    try {
        const res = await api(cookie, '/api/v1/admin/sync', { method: 'POST', timeout: 35000 })
        if (res.status === 200 && res.data && res.data.results) {
            res.data.results.forEach((r) => {
                console.log('   ' + (r.source || '') + ' → 新增 ' + (r.added ?? 0) + ' 条')
            })
        } else if (res.status === 504) {
            console.log('   网关超时（正常）：采集已在后台继续，几分钟后数据到位')
        } else {
            console.log('   采集接口返回 HTTP ' + res.status)
        }
    } catch (e) {
        if (/timeout|abort/i.test(e.message || '')) {
            console.log('   请求已发出，采集在后台继续（超过网关时限）')
        } else {
            console.log('   触发失败（来源已加上，下次定时采集会补上）：' + e.message)
        }
    }

    console.log('完成：处理 ' + pending.length + ' 条申请，新增 ' + added + ' 个来源')
    process.exit(0)
})().catch((e) => {
    console.log('ERR', e.message)
    process.exit(1)
})
