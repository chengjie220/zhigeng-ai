/**
 * 节日与节气：交给 lunar-javascript 按实历换算，不手抄日期表。
 * 与网站版同一套分类：法定节日标红、纪念日标橙、节气标青。
 */
const lunar = require('lunar-javascript')

const Solar = lunar.Solar

const HOLIDAYS = ['元旦节', '除夕', '春节', '元宵节', '劳动节', '端午节', '中秋节', '国庆节']
const FESTIVALS = [
    '情人节', '妇女节', '植树节', '青年节', '儿童节', '建党节', '建军节',
    '教师节', '重阳节', '圣诞节', '平安夜', '母亲节', '父亲节', '龙头节', '腊八节',
]
const NOTABLE_TERMS = ['清明', '冬至']

const cache = {}

function pick(list, target) {
    return list.indexOf(target) >= 0
}

/**
 * @param {string} dateISO YYYY-MM-DD
 * @returns {{marks: Array<{name: string, kind: string}>, lunar: string}}
 */
function dayInfoOf(dateISO) {
    if (cache[dateISO]) return cache[dateISO]
    const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(dateISO || ''))
    if (!m) return { marks: [], lunar: '' }

    const solar = Solar.fromYmd(Number(m[1]), Number(m[2]), Number(m[3]))
    const ld = solar.getLunar()

    const marks = []
    const names = solar.getFestivals().concat(ld.getFestivals())
    names.forEach((name) => {
        if (pick(HOLIDAYS, name)) marks.push({ name: name, kind: 'holiday' })
        else if (pick(FESTIVALS, name)) marks.push({ name: name, kind: 'festival' })
    })

    const term = ld.getJieQi()
    if (term) {
        marks.push({ name: term, kind: pick(NOTABLE_TERMS, term) ? 'holiday' : 'term' })
    }

    const seen = {}
    const unique = marks.filter((item) => {
        if (seen[item.name]) return false
        seen[item.name] = true
        return true
    })
    const rank = { holiday: 0, festival: 1, term: 2 }
    unique.sort((a, b) => rank[a.kind] - rank[b.kind])

    const dayNum = ld.getDay()
    const info = {
        marks: unique.slice(0, 2),
        lunar: dayNum === 1 ? ld.getMonthInChinese() + '月' : ld.getDayInChinese(),
    }
    cache[dateISO] = info
    return info
}

/** 页头一句「今天是什么日子」 */
function todayHeadline(date) {
    const d = date || new Date()
    const pad = (n) => (n < 10 ? '0' + n : String(n))
    const iso = d.getFullYear() + '-' + pad(d.getMonth() + 1) + '-' + pad(d.getDate())
    const info = dayInfoOf(iso)
    const weekday = ['周日', '周一', '周二', '周三', '周四', '周五', '周六'][d.getDay()]
    const dateText = d.getMonth() + 1 + ' 月 ' + d.getDate() + ' 日 · ' + weekday

    const festive = info.marks.filter((mk) => mk.kind !== 'term')[0]
    if (festive) return dateText + ' · 今天是' + festive.name
    if (info.marks.length) return dateText + ' · 今日' + info.marks[0].name
    return info.lunar ? dateText + ' · 农历' + info.lunar : dateText
}

module.exports = { dayInfoOf, todayHeadline }
