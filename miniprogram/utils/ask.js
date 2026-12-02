/**
 * 「问知更」的检索与提示词组装。
 *
 * 思路与网站一致的简化版：先从云库按关键词召回相关通知，
 * 再把这几条的材料交给模型，让它只依据材料回答并标出来源。
 * 不做多轮记忆，每次问答都是一次独立检索。
 */
const { cloud } = require('./cloud')

const TABLE = 'notices'
const COLUMNS = 'notice_no,title,category,source_name,published_at,deadline_date,summary,body_text'

/** 问句里常见的虚词，切词前先去掉，避免用「什么」「最近」去匹配标题 */
const STOP_WORDS = [
    '请问', '有没有', '有什么', '是什么', '哪些', '哪个', '最近', '近期', '现在',
    '怎么', '如何', '可以', '能不能', '需不需要', '要不要', '学校', '我们', '我想',
    '的话', '一些', '相关', '关于', '方面',
]

function extractKeywords(question) {
    let s = String(question || '')
    STOP_WORDS.forEach((w) => {
        s = s.split(w).join(' ')
    })
    const parts = s
        .split(/[\s,，。？?！!、；;：:（）()\[\]「」“”"'']+/)
        .map((w) => w.trim())
        .filter((w) => w.length >= 2)
    // 去掉被更长关键词包含的短词，减少无效 or 条件
    const uniq = []
    parts.forEach((w) => {
        if (!uniq.some((u) => u.indexOf(w) >= 0 || w.indexOf(u) >= 0)) uniq.push(w)
    })
    return uniq.slice(0, 4)
}

/** 按关键词召回，返回最多 limit 条；召回为空时退回最近发布 */
async function searchNotices(question, limit) {
    const max = limit || 6
    const kws = extractKeywords(question)

    if (kws.length) {
        const pattern = kws
            .map((k) => 'title.ilike.%' + k + '%,summary.ilike.%' + k + '%')
            .join(',')
        try {
            const { data, error } = await cloud.database
                .from(TABLE)
                .select(COLUMNS)
                .or(pattern)
                .order('published_at', { ascending: false })
                .range(0, max - 1)
            if (!error && data && data.length) return { list: data, keywords: kws }
        } catch (e) {
            // 落到下面的兜底
        }
    }

    try {
        const { data } = await cloud.database
            .from(TABLE)
            .select(COLUMNS)
            .order('published_at', { ascending: false })
            .range(0, max - 1)
        return { list: data || [], keywords: kws }
    } catch (e) {
        return { list: [], keywords: kws, error: e.message }
    }
}

function shortDate(iso) {
    if (!iso) return ''
    const m = /^\d{4}-(\d{2})-(\d{2})$/.exec(iso)
    return m ? Number(m[1]) + '月' + Number(m[2]) + '日' : iso
}

/** 把召回结果拼成材料清单，正文只取前 300 字，避免提示词过长 */
function buildMaterials(list) {
    return list
        .map((n, i) => {
            const body = (n.body_text || '').replace(/\s+/g, ' ').slice(0, 300)
            const deadline = n.deadline_date ? '截止 ' + shortDate(n.deadline_date) : '未写截止日期'
            return (
                '[' + (i + 1) + '] ' + n.title + '\n' +
                '类别：' + (n.category || '未分类') + '｜' + deadline + '｜来源：' + (n.source_name || '') + '\n' +
                '内容：' + (body || n.summary || '（无正文）')
            )
        })
        .join('\n\n')
}

const SYSTEM_PROMPT =
    '你是成都大学校园机会助手，负责帮同学从校内通知里找信息。\n' +
    '规则：\n' +
    '1. 只依据用户提供的材料回答，材料里没有的就直说「通知里没写」，不要凭常识补充。\n' +
    '2. 回答先给一句结论，再列要点，最多 5 条，每条尽量短。\n' +
    '3. 引用材料时在句末标出编号，例如（见 2）。\n' +
    '4. 涉及截止日期时原样写出日期，不要推算。\n' +
    '5. 不要输出 Markdown 表格和代码块。'

function buildMessages(question, list) {
    const materials = buildMaterials(list)
    const user =
        '以下是检索到的校内通知材料：\n\n' + materials + '\n\n' +
        '我的问题：' + question + '\n\n' +
        '请只依据上面的材料回答，并在句末标出引用的编号。'
    return [
        { role: 'system', content: SYSTEM_PROMPT },
        { role: 'user', content: user },
    ]
}

/** 引用卡片只保留展示需要的字段，避免页面 data 里塞大正文 */
function toCitation(n, index) {
    return {
        index: index + 1,
        id: n.notice_no,
        title: n.title,
        category: n.category || '',
        deadlineText: n.deadline_date ? '截止 ' + shortDate(n.deadline_date) : '',
    }
}

module.exports = {
    extractKeywords,
    searchNotices,
    buildMessages,
    buildMaterials,
    toCitation,
}
