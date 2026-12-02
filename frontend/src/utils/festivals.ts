/**
 * 「今天是什么日子」：节日与二十四节气。
 *
 * 日期不手写死表——农历节日与节气每年都在变，手抄一遍错一天就是整页错，
 * 所以交给 lunar-javascript 按公历日期换算。这里只负责分类与取舍：
 * 哪些日子值得在周历的列头上占一行。
 */
import lunar from 'lunar-javascript'

export type DayMarkKind = 'holiday' | 'festival' | 'term'

export interface DayMark {
  /** 展示名，如「国庆节」「春分」 */
  name: string
  kind: DayMarkKind
}

export interface DayInfo {
  /** 最多两个：节日优先，节气在后 */
  marks: DayMark[]
  /** 农历日；初一显示月份，如「八月」「廿一」 */
  lunar: string
}

/** 真会放假、大家会过的节 */
const HOLIDAYS = new Set(['元旦节', '除夕', '春节', '元宵节', '劳动节', '端午节', '中秋节', '国庆节'])

/** 值得提一句、但不放假的纪念日 */
const FESTIVALS = new Set([
  '情人节',
  '妇女节',
  '植树节',
  '青年节',
  '儿童节',
  '建党节',
  '建军节',
  '教师节',
  '重阳节',
  '圣诞节',
  '平安夜',
  '母亲节',
  '父亲节',
  '龙头节',
  '腊八节',
])

/** 民俗里当节过的节气 */
const NOTABLE_TERMS = new Set(['清明', '冬至'])

const cache = new Map<string, DayInfo>()
const EMPTY: DayInfo = { marks: [], lunar: '' }

function rank(mark: DayMark): number {
  if (mark.kind === 'holiday') return 0
  if (mark.kind === 'festival') return 1
  return 2
}

/**
 * 取某一天的节日、节气与农历日。
 * @param date `YYYY-MM-DD`
 */
export function dayInfoOf(date: string): DayInfo {
  const cached = cache.get(date)
  if (cached) return cached

  const matched = /^(\d{4})-(\d{2})-(\d{2})$/.exec(date)
  if (!matched) return EMPTY

  const solar = lunar.Solar.fromYmd(Number(matched[1]), Number(matched[2]), Number(matched[3]))
  const lunarDate = solar.getLunar()

  const marks: DayMark[] = []
  const names = [...solar.getFestivals(), ...lunarDate.getFestivals()]
  for (const name of names) {
    if (HOLIDAYS.has(name)) marks.push({ name, kind: 'holiday' })
    else if (FESTIVALS.has(name)) marks.push({ name, kind: 'festival' })
  }

  const term = lunarDate.getJieQi()
  if (term) {
    marks.push({ name: term, kind: NOTABLE_TERMS.has(term) ? 'holiday' : 'term' })
  }

  const seen = new Set<string>()
  const unique = marks.filter((mark) => {
    if (seen.has(mark.name)) return false
    seen.add(mark.name)
    return true
  })
  unique.sort((a, b) => rank(a) - rank(b))

  const day = lunarDate.getDay()
  const info: DayInfo = {
    marks: unique.slice(0, 2),
    lunar: day === 1 ? `${lunarDate.getMonthInChinese()}月` : lunarDate.getDayInChinese(),
  }
  cache.set(date, info)
  return info
}

/** 一句话说明「今天是什么日子」，给页头用；没有节日就给农历。 */
export function todayHeadline(date: Date): string {
  const iso = `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(
    date.getDate(),
  ).padStart(2, '0')}`
  const info = dayInfoOf(iso)
  const weekday = ['周日', '周一', '周二', '周三', '周四', '周五', '周六'][date.getDay()]
  const dateText = `${date.getMonth() + 1} 月 ${date.getDate()} 日 · ${weekday}`
  const festive = info.marks.find((mark) => mark.kind !== 'term')
  if (festive) return `${dateText} · 今天是${festive.name}`
  if (info.marks.length > 0) return `${dateText} · 今日${info.marks[0].name}`
  return info.lunar ? `${dateText} · 农历${info.lunar}` : dateText
}
