/**
 * 清掉云库里「截止日期早于发布日期」的记录。
 *
 * 这类数据必是抽取误判：把活动结束日、或「截至…累计…」里的统计日期当成了报名截止。
 * 后端已修正规则并在同步时自查，这里负责把已经落在云库的旧数据一起修掉。
 *
 * 需要 UPDATE 权限，平时云库是只读 + 只增。用完请立刻收回：
 *   GRANT UPDATE ON notices TO anon, authenticated;  + 一条 FOR UPDATE 的 RLS 策略
 *
 * 用法：node scripts/fix-cloud-deadlines.js --dry   # 只看要改哪几条
 *       node scripts/fix-cloud-deadlines.js         # 真正写入
 */
const { createWorkBuddyCloud } = require('@tencent-ai/workbuddy-cloud-sdk')

const cloud = createWorkBuddyCloud({
    endpoint: 'https://mp-api.app.workbuddy.host',
    publishableKey: 'wbpk_p4lltlY4rUt3troM3YJvdi_axCy8k8Ir44EptGRKKplnHTAmxpssaL9',
})

const DRY = process.argv.includes('--dry')

function iso(v) {
    return v ? String(v).slice(0, 10) : ''
}

async function main() {
    const { data, error } = await cloud.database
        .from('notices')
        .select('notice_no,title,published_at,deadline_date,deadline_time')
        .range(0, 999)

    if (error) {
        console.log('读取失败：', error.message || JSON.stringify(error))
        process.exit(1)
    }

    const bad = (data || []).filter(
        (r) => r.deadline_date && iso(r.published_at) && iso(r.deadline_date) < iso(r.published_at)
    )

    console.log('云库共 %d 条，其中「截止早于发布」%d 条', (data || []).length, bad.length)
    bad.forEach((r) => {
        console.log('  no=%s  %s < %s  %s', r.notice_no, iso(r.deadline_date), iso(r.published_at), (r.title || '').slice(0, 30))
    })

    if (!bad.length) {
        console.log('无需修复')
        return
    }
    if (DRY) {
        console.log('\n--dry：未写入')
        return
    }

    let ok = 0
    let fail = 0
    for (const r of bad) {
        const { error: err } = await cloud.database
            .from('notices')
            .update({ deadline_date: null, deadline_time: null })
            .eq('notice_no', r.notice_no)
        if (err) {
            fail += 1
            console.log('  写入失败 no=%s：%s', r.notice_no, err.message || JSON.stringify(err))
        } else {
            ok += 1
        }
    }
    console.log('\n完成：成功 %d 条，失败 %d 条', ok, fail)
}

main().then(() => process.exit(0)).catch((e) => {
    console.log('异常：', e.message)
    process.exit(1)
})
