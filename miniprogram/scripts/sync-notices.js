/**
 * 从线上接口同步新通知到小程序云库。
 *
 * 只做「新增」：按 notice_no 去重，已存在的绝不覆盖（避免把云端手工改过的内容冲掉）。
 * 需要云库对 anon 开放 INSERT 权限；UPDATE / DELETE 始终关闭。
 *
 * 用法：
 *   node scripts/sync-notices.js --dry     # 只看会新增几条
 *   node scripts/sync-notices.js           # 真正写入
 */
const { createWorkBuddyCloud } = require('@tencent-ai/workbuddy-cloud-sdk')

const SITE = 'https://zhigeng-ai.app.workbuddy.host'
const SHARECODE = 'PKKBDFBILY'

const cloud = createWorkBuddyCloud({
    endpoint: 'https://mp-api.app.workbuddy.host',
    publishableKey: 'wbpk_p4lltlY4rUt3troM3YJvdi_axCy8k8Ir44EptGRKKplnHTAmxpssaL9',
})

const DRY = process.argv.includes('--dry')

/** 换到访问码对应的 cookie，线上接口靠它鉴权 */
async function getCookie() {
    const res = await fetch(SITE + '/?sharecode=' + SHARECODE, { redirect: 'manual' })
    const raw = res.headers.getSetCookie ? res.headers.getSetCookie() : []
    const pairs = raw.map((c) => c.split(';')[0]).filter(Boolean)
    if (!pairs.length) throw new Error('没能拿到访问凭证，sharecode 可能已失效')
    return pairs.join('; ')
}

async function apiGet(cookie, path) {
    const res = await fetch(SITE + path, { headers: { Cookie: cookie } })
    if (!res.ok) throw new Error(path + ' → HTTP ' + res.status)
    return res.json()
}

function clean(text) {
    if (!text) return ''
    return String(text).replace(/\r\n/g, '\n').replace(/[ \t]+\n/g, '\n').replace(/\n{3,}/g, '\n\n').trim()
}

function toRow(d) {
    return {
        notice_no: d.id,
        title: d.title,
        category: d.category || '其他通知',
        source_name: d.source_name || '',
        published_at: d.published_at || null,
        deadline_date: d.deadline_date || null,
        deadline_time: d.deadline_time || null,
        summary: (d.summary || '').slice(0, 300),
        body_text: clean(d.body_text),
        audience: Array.isArray(d.audience) ? d.audience.slice(0, 5) : [],
        original_url: d.original_url || '',
    }
}

;(async () => {
    console.log('1/4 获取访问凭证…')
    const cookie = await getCookie()

    console.log('2/4 拉取线上通知列表…')
    const list = await apiGet(cookie, '/api/v1/notices?page=1&page_size=100')
    const items = list.items || []
    console.log('   线上共', list.total, '条，本页', items.length, '条')

    console.log('3/4 读取云库已有编号…')
    const { data: existing, error } = await cloud.database
        .from('notices')
        .select('notice_no')
        .range(0, 999)
    if (error) throw new Error('读取云库失败：' + (error.message || JSON.stringify(error)))
    const have = {}
    ;(existing || []).forEach((r) => {
        have[r.notice_no] = true
    })
    console.log('   云库已有', Object.keys(have).length, '条')

    const missing = items.filter((it) => !have[it.id])
    console.log('4/4 需要新增', missing.length, '条')
    if (!missing.length) {
        console.log('已是最新，无需同步。')
        process.exit(0)
    }

    let ok = 0
    let fail = 0
    for (const it of missing) {
        if (DRY) {
            console.log('   [dry] 将新增 #' + it.id + ' ' + it.title.slice(0, 30))
            continue
        }
        // 列表里的字段不全，逐条取详情拿正文
        const detail = await apiGet(cookie, '/api/v1/notices/' + it.id)
        const row = toRow(detail)
        const { error: insErr } = await cloud.database.from('notices').insert(row)
        if (insErr) {
            fail += 1
            console.log('   ✗ #' + it.id + ' ' + (insErr.message || JSON.stringify(insErr)))
        } else {
            ok += 1
            console.log('   ✓ #' + it.id + ' ' + row.title.slice(0, 26))
        }
    }

    console.log(DRY ? '演练结束。' : '同步完成：新增 ' + ok + ' 条，失败 ' + fail + ' 条')
    process.exit(fail > 0 ? 1 : 0)
})().catch((e) => {
    console.log('ERR', e.message)
    process.exit(1)
})
