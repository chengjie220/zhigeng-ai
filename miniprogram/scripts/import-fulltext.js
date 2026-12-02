/**
 * 把通知全文写回云库 notices.body_text。
 * 数据来源：本机已抓取的 full_details.json（不经过对话传输，避免超限）。
 * 用法：node scripts/import-fulltext.js [--limit N] [--dry]
 */
const fs = require('fs')
const path = require('path')
const { createWorkBuddyCloud } = require('@tencent-ai/workbuddy-cloud-sdk')

const SRC = process.env.SRC_FILE || 'C:/Users/13378/AppData/Local/Temp/full_details.json'

const cloud = createWorkBuddyCloud({
  endpoint: 'https://mp-api.app.workbuddy.host',
  publishableKey: 'wbpk_p4lltlY4rUt3troM3YJvdi_axCy8k8Ir44EptGRKKplnHTAmxpssaL9',
})

const args = process.argv.slice(2)
const LIMIT = args.includes('--limit') ? Number(args[args.indexOf('--limit') + 1]) : Infinity
const DRY = args.includes('--dry')

function clean(text) {
    if (!text) return ''
    return String(text)
        .replace(/\r\n/g, '\n')
        .replace(/[ \t]+\n/g, '\n')
        .replace(/\n{3,}/g, '\n\n')
        .trim()
}

;(async () => {
    const raw = JSON.parse(fs.readFileSync(SRC, 'utf8'))
    const items = raw.filter((d) => d && d.id && d.body_text)
    console.log(`待写入 ${items.length} 条，总字数 ${items.reduce((n, d) => n + d.body_text.length, 0)}`)

    let ok = 0
    let fail = 0
    const targets = items.slice(0, LIMIT)

    for (let i = 0; i < targets.length; i += 1) {
        const d = targets[i]
        const body = clean(d.body_text)
        if (DRY) {
            console.log(`[dry] #${d.id} ${body.length} 字`)
            continue
        }
        const { error } = await cloud.database
            .from('notices')
            .update({ body_text: body })
            .eq('notice_no', d.id)
        if (error) {
            fail += 1
            console.log(`✗ #${d.id} ${error.message || JSON.stringify(error)}`)
        } else {
            ok += 1
            if ((i + 1) % 10 === 0 || i === targets.length - 1) {
                console.log(`进度 ${i + 1}/${targets.length}，成功 ${ok}，失败 ${fail}`)
            }
        }
    }

    console.log(`完成：成功 ${ok}，失败 ${fail}`)
    process.exit(fail > 0 ? 1 : 0)
})().catch((e) => {
    console.log('ERR', e.message)
    process.exit(1)
})
