const repo = require('../../utils/notice-repo')
const subs = require('../../utils/subscriptions')
const prefs = require('../../utils/category-prefs')
const tags = require('../../utils/custom-tags')
const { todayHeadline } = require('../../utils/festivals')
const { startOfWeek, addDays, isoOf } = require('../../utils/format')

const PAGE_SIZE = 15

/** 分类条里的两个特殊项：关注集合 / 不筛选 */
const CHIP_FOCUS = '__focus__'
const CHIP_ALL = '__all__'
const TAG_PREFIX = 'tag:'

const CATEGORY_COLOR = {
    竞赛: '#2e7d60',
    活动: '#d98324',
    公示: '#6b7280',
    招投标: '#3d8f9e',
    考试安排: '#7c5cbf',
    选课成绩: '#a9681a',
}

/**
 * 去掉标题末尾的来源站点后缀。
 * 采集来的标题常带「…培训讲座-成都大学图书馆」，同一来源整屏重复，很吵。
 * 只在后缀确实是来源名时才截，避免误伤「XX-成大学报」这类正文标题。
 */
function cleanTitle(title, source) {
    const t = (title || '').trim()
    if (!t || !source) return t
    const m = t.match(/[-—–|｜]\s*([^-—–|｜]{2,20})$/)
    if (!m) return t
    const tail = m[1].trim()
    if (tail.length < 2) return t
    if (source.indexOf(tail) < 0 && tail.indexOf(source.split('·')[0].trim()) < 0) return t
    return t.slice(0, m.index).trim()
}

/** 来源名只留第一段：「创新创业学院 · 双创通知」→「创新创业学院」 */
function shortSource(source) {
    return (source || '').split('·')[0].trim()
}

/** 把截止文案压成胶囊里能放下的几个字 */
function shortDeadline(item) {
    if (!item.hasDeadline) return ''
    switch (item.deadlineState) {
        case 'today':
            return '今天截止'
        case 'soon': {
            const m = (item.deadlineText || '').match(/^(\d+)\s*天后/)
            return m ? m[1] + ' 天后' : '明天截止'
        }
        case 'expired':
            return '已截止'
        default:
            return (item.deadlineText || '').slice(0, 5)
    }
}

function decorate(item) {
    return Object.assign({}, item, {
        categoryColor: CATEGORY_COLOR[item.category] || '#8a9199',
        title: cleanTitle(item.title, item.source),
        source: shortSource(item.source),
        deadlineChip: shortDeadline(item),
    })
}

Page({
    data: {
        viewState: 'loading',
        headline: '',
        keyword: '',
        category: CHIP_ALL,
        chips: [],
        categoryCount: 0,
        focusCount: 0,
        focusActive: false,
        catSheet: false,
        catRows: [],
        tags: [],
        popTop: 0,
        popRight: 24,
        sort: 'latest',
        list: [],
        total: 0,
        hasMore: false,
        loadingMore: false,
        errorMsg: '',
        emptyTitle: '',
        emptyDesc: '',
        // 未读提示（本地订阅）
        newCount: 0,
        showNewTip: false,
        hasKeywords: false,
        // 本周截止提示：一条轻量提醒，不是卡片区
        deadlineTip: null,
    },

    onLoad() {
        this.page = 0
        this.active = []
        this.expired = []
        this.expiredLoaded = false
        this.activeTotal = 0
        this.expiredTotal = 0
        this.catAll = []
        this.catNames = []
        this.focused = []
        this.tagList = tags.read()
        this.setData({ tags: this.tagList })
        this.lastMutedKey = (subs.readMuted() || []).slice().sort().join('|')
        subs.ensureInited()
        this.setData({ headline: todayHeadline(new Date()) })
        this.bootstrap()
        this.checkUnread()
        this.loadDeadlineTip()
        // 兜底：真机上请求若既不成功也不报错（域名被拦、网络黑洞），避免永远转圈
        this.guard = setTimeout(() => {
            if (this.data.viewState === 'loading') {
                this.setData({
                    viewState: 'error',
                    errorMsg: '等了 15 秒还没读到数据，可能是手机网络到云端不通',
                })
            }
        }, 15000)
    },

    /** 先把类别拉回来（分类条要用），再拉列表，避免首屏闪一下只有「全部」 */
    async bootstrap() {
        await this.loadCategories()
        this.load(true)
    },

    /** 类别完全由数据推导：新来源带来的「讲座」「其他通知」会自动出现在分类条里 */
    async loadCategories() {
        // 别的页面/上次会话可能改过标签，重新进首页要先同步回来
        this.tagList = tags.read()
        this.setData({ tags: this.tagList })
        this.lastMutedKey = (subs.readMuted() || []).slice().sort().join('|')
        const muted = subs.readMuted()
        this.lastMutedKey = (muted || []).slice().sort().join('|')
        const res = await repo.fetchCategories(muted)
        this.catAll = res.error ? [] : res.list
        const counts = {}
        this.catAll.forEach((c) => {
            counts[c.name] = c.count
        })
        this.catNames = this.catAll
            .map((c) => c.name)
            .sort(
                (a, b) => prefs.orderOf(a) - prefs.orderOf(b) || (counts[b] || 0) - (counts[a] || 0)
            )
        this.applyFocus(prefs.readFocus() || [], false)
    },

    /**
     * 把关注集合落到 data：决定分类条长什么样、当前选中项是否还合法。
     * @param {string[]} focused 关注类别
     * @param {boolean} keep 保留当前选中项（用户刚切换勾选时用）
     */
    applyFocus(focused, keep) {
        const names = this.catNames || []
        const valid = (focused || []).filter((n) => names.indexOf(n) >= 0)
        // 勾满等于不筛选，不必多一次 in 查询
        const hasFocus = valid.length > 0 && valid.length < names.length
        this.focused = hasFocus ? valid : []

        const chips = []
        if (hasFocus) chips.push({ key: CHIP_FOCUS, label: '我关注的 ' + valid.length })
        chips.push({ key: CHIP_ALL, label: '全部' })
        ;(this.tagList || []).forEach((t) => chips.push({ key: TAG_PREFIX + t, label: t, tag: true }))
        names.forEach((n) => chips.push({ key: n, label: n }))

        let category = this.data.category
        if (!keep || !chips.some((c) => c.key === category)) {
            category = hasFocus ? CHIP_FOCUS : CHIP_ALL
        }
        this.setData({
            chips,
            focusCount: valid.length,
            focusActive: hasFocus,
            categoryCount: names.length,
            category,
        })
    },

    /** 小浮层贴在「关注 N/M」按钮下方，先量按钮位置再定位 */
    openCatSheet() {
        const rows = prefs.buildFlat(this.catAll, this.focused)
        this.setData({ catSheet: true, catRows: rows })
        wx.createSelectorQuery()
            .in(this)
            .select('.cat-more')
            .boundingClientRect((rect) => {
                if (!rect) return
                const info = wx.getWindowInfo ? wx.getWindowInfo() : wx.getSystemInfoSync()
                this.setData({
                    popTop: Math.round(rect.bottom + 8),
                    popRight: Math.max(12, Math.round(info.windowWidth - rect.right)),
                })
            })
            .exec()
    },

    closeCatSheet() {
        this.setData({ catSheet: false })
    },

    /** 勾/取消一类：即时保存并刷新列表，不用再点「确定」 */
    toggleCat(e) {
        const name = e.currentTarget.dataset.name
        const next = this.focused.slice()
        const i = next.indexOf(name)
        if (i >= 0) next.splice(i, 1)
        else next.push(name)
        this.commitFocus(next)
    },

    selectAllCats() {
        this.commitFocus(this.catNames.slice())
    },

    clearCats() {
        this.commitFocus([])
    },

    commitFocus(keys) {
        const names = this.catNames || []
        const valid = (keys || []).filter((n) => names.indexOf(n) >= 0)
        prefs.writeFocus(valid)
        // 改完关注就回到「我关注的」视图，否则用户勾了半天看不到列表变化
        this.applyFocus(valid, false)
        this.setData({ catRows: prefs.buildFlat(this.catAll, this.focused) })
        this.load(true)
    },

    onShow() {
        if (this.page === undefined) return
        subs.ensureInited()
        this.checkUnread()
        this.loadDeadlineTip()
        // 从「我的 → 订阅」回来时来源屏蔽可能变了：类别条和列表都要跟着重算
        const mutedKey = (subs.readMuted() || []).slice().sort().join('|')
        if (mutedKey !== this.lastMutedKey) {
            this.lastMutedKey = mutedKey
            this.reloadAll()
        }
    },

    async reloadAll() {
        await this.loadCategories()
        this.load(true)
    },

    /** 数一下订阅范围内有多少条是上次之后新入库的 */
    async checkUnread() {
        const lastSeen = subs.readLastSeen()
        if (!lastSeen) return
        const res = await repo.countUnread(lastSeen, subs.readMuted(), subs.readKeywords())
        if (res.error) return
        const n = res.count
        this.setData({
            newCount: n,
            showNewTip: n > 0,
            hasKeywords: subs.readKeywords().length > 0,
        })
        subs.applyBadge(n)
    },

    /** 本周截止提示：一次查本周，再在本地分出「今天」几条 */
    async loadDeadlineTip() {
        const monday = startOfWeek(new Date())
        const res = await repo.fetchByRange(isoOf(monday), isoOf(addDays(monday, 6)))
        if (res.error || !res.list.length) {
            this.setData({ deadlineTip: null })
            return
        }
        const today = isoOf(new Date())
        const todayCount = res.list.filter((e) => e.deadlineDate === today).length
        this.setData({
            deadlineTip: {
                text: todayCount
                    ? '今天有 ' + todayCount + ' 条要截止'
                    : '本周还有 ' + res.list.length + ' 条要截止',
            },
        })
    },

    openCalendar() {
        wx.switchTab({ url: '/pages/calendar/calendar' })
    },

    /** 用户点了「知道了」：记下已读，收起提示 */
    dismissNewTip() {
        subs.markSeen()
        subs.applyBadge(0)
        this.setData({ showNewTip: false, newCount: 0 })
        this.load(true)
    },

    openSubscribe() {
        wx.navigateTo({ url: '/pages/subscribe/subscribe' })
    },

    onUnload() {
        if (this.guard) clearTimeout(this.guard)
        if (this.timer) clearTimeout(this.timer)
    },

    onPullDownRefresh() {
        subs.markSeen()
        subs.applyBadge(0)
        this.setData({ showNewTip: false, newCount: 0 })
        this.loadDeadlineTip()
        this.load(true).then(() => wx.stopPullDownRefresh())
    },

    onReachBottom() {
        this.loadMore()
    },

    /**
     * 重新取第一页。
     * 默认「最新发布」= 未截止主序列 + 一周内已截止沉底；「快截止」只取还有截止日期的。
     */
    async load(reset) {
        if (reset) {
            this.page = 0
            this.active = []
            this.expired = []
            this.expiredLoaded = false
            this.activeTotal = 0
            this.expiredTotal = 0
            this.setData({ viewState: this.data.list.length ? 'ready' : 'loading' })
        }
        const base = {
            category: this.data.category,
            categories: this.queryCategories(),
            tag: this.queryTag(),
            muted: subs.readMuted(),
            keyword: this.data.keyword,
            page: 0,
            pageSize: PAGE_SIZE,
        }
        const res =
            this.data.sort === 'deadline'
                ? await repo.fetchUpcoming(base)
                : await repo.fetchActive(base)
        if (res.error) {
            if (this.guard) clearTimeout(this.guard)
            this.setData({ viewState: this.data.list.length ? 'ready' : 'error', errorMsg: res.error })
            return
        }
        this.active = res.list
        this.activeTotal = res.total
        if (this.data.sort === 'deadline') {
            this.expired = []
            this.expiredTotal = 0
            this.expiredLoaded = true
        } else if (this.active.length >= this.activeTotal) {
            // 主序列一屏就装下了，顺手把沉底区一起取回
            await this.loadExpired()
        }
        if (this.guard) clearTimeout(this.guard)
        this.applyList()
    },

    /** 沉底区：截止后一周内，最多 30 条 */
    async loadExpired() {
        const res = await repo.fetchExpired({
            category: this.data.category,
            categories: this.queryCategories(),
            tag: this.queryTag(),
            muted: subs.readMuted(),
            keyword: this.data.keyword,
        })
        this.expiredLoaded = true
        if (res.error) return
        this.expired = res.list
        this.expiredTotal = res.total
    },

    /** 把两段拼成渲染列表，并在已截止区第一条上挂小标题 */
    applyList() {
        const list = this.active.concat(this.expired).map(decorate)
        if (this.expired.length) {
            const first = list[this.active.length]
            first.sectionTitle = '已截止'
            first.sectionNote = '超过 ' + repo.EXPIRED_KEEP_DAYS + ' 天自动收起'
        }
        const activeDone = this.active.length >= this.activeTotal
        let empty =
            this.data.sort === 'deadline'
                ? {
                      title: '眼下没有未截止的机会',
                      desc: '「快截止」只列今天及以后还有截止日期；切回「最新发布」看全部',
                  }
                : { title: '没有匹配的通知', desc: '换个关键词，或把分类切回「全部」' }
        if (this.data.category === CHIP_FOCUS) {
            empty = {
                title: '关注的类别里没有新内容',
                desc: '点分类条右侧的「关注」，多勾几类试试',
            }
        } else if (
            !list.length &&
            this.data.category === CHIP_ALL &&
            this.data.sort === 'latest' &&
            !this.data.keyword &&
            (subs.readMuted() || []).length
        ) {
            empty = {
                title: '这些来源你都取消订阅了',
                desc: '去「我的 → 订阅」把来源加回来，就能继续看到内容',
            }
        } else if (this.queryTag()) {
            empty = {
                title: '「' + this.queryTag() + '」下还没有通知',
                desc: '换个词试试，或点「全部」看所有类别',
            }
        }
        this.setData({
            viewState: list.length ? 'ready' : 'empty',
            list,
            total: this.activeTotal + this.expiredTotal,
            hasMore: !activeDone || !this.expiredLoaded,
            emptyTitle: empty.title,
            emptyDesc: empty.desc,
            errorMsg: '',
        })
    },

    async loadMore() {
        if (!this.data.hasMore || this.data.loadingMore) return
        this.setData({ loadingMore: true })
        if (this.active.length < this.activeTotal) {
            const page = (this.page || 0) + 1
            const fetch = this.data.sort === 'deadline' ? repo.fetchUpcoming : repo.fetchActive
            const res = await fetch({
                category: this.data.category,
                categories: this.queryCategories(),
                tag: this.queryTag(),
                muted: subs.readMuted(),
                keyword: this.data.keyword,
                page,
                pageSize: PAGE_SIZE,
            })
            if (res.error) {
                this.setData({ loadingMore: false })
                wx.showToast({ title: res.error, icon: 'none' })
                return
            }
            this.page = page
            this.active = this.active.concat(res.list)
            this.activeTotal = res.total
            if (this.active.length >= this.activeTotal) await this.loadExpired()
        } else if (!this.expiredLoaded) {
            await this.loadExpired()
        }
        this.setData({ loadingMore: false })
        this.applyList()
    },

    onKeywordInput(e) {
        const keyword = e.detail.value
        this.setData({ keyword })
        if (this.timer) clearTimeout(this.timer)
        this.timer = setTimeout(() => this.load(true), 350)
    },

    clearKeyword() {
        if (this.timer) clearTimeout(this.timer)
        this.setData({ keyword: '' })
        this.load(true)
    },

    onCategoryTap(e) {
        const category = e.currentTarget.dataset.category
        if (category === this.data.category) return
        this.setData({ category })
        this.load(true)
    },

    /** 「我关注的」视图才带 in 条件；「全部」和单类不走这里 */
    queryCategories() {
        return this.data.category === CHIP_FOCUS ? this.focused : null
    },

    /** 当前选中的自定义标签（没有就返回空串） */
    queryTag() {
        const c = this.data.category
        return typeof c === 'string' && c.indexOf(TAG_PREFIX) === 0 ? c.slice(TAG_PREFIX.length) : ''
    },

    /** 新建标签：用系统弹窗收词，加完直接切到这个标签看结果 */
    addTag() {
        wx.showModal({
            title: '新建标签',
            editable: true,
            placeholderText: '如：考公、挑战杯、支教',
            confirmText: '添加',
            success: (res) => {
                if (!res.confirm) return
                const out = tags.add(res.content)
                this.tagList = out.tags
                this.setData({ tags: out.tags })
                this.applyFocus(this.focused, true)
                if (!out.ok) {
                    wx.showToast({ title: out.error, icon: 'none' })
                    return
                }
                const name = tags.sanitize(res.content)
                this.setData({ category: TAG_PREFIX + name, catSheet: false })
                this.load(true)
            },
        })
    },

    /** 浮层里点标签：选中并收起浮层 */
    pickTag(e) {
        const name = e.currentTarget.dataset.name
        this.setData({ category: TAG_PREFIX + name, catSheet: false })
        this.load(true)
    },

    removeTag(e) {
        const name = e.currentTarget.dataset.name
        this.tagList = tags.remove(name)
        this.setData({ tags: this.tagList })
        this.applyFocus(this.focused, true)
        if (this.data.category === TAG_PREFIX + name) {
            this.setData({ category: this.focused.length ? CHIP_FOCUS : CHIP_ALL })
            this.load(true)
        }
    },

    onSortTap(e) {
        const sort = e.currentTarget.dataset.sort
        if (sort === this.data.sort) return
        this.setData({ sort })
        this.load(true)
    },

    openDetail(e) {
        const id = e.currentTarget.dataset.id
        wx.navigateTo({ url: '/pages/detail/detail?id=' + id })
    },

    openAsk() {
        wx.navigateTo({ url: '/pages/ask/ask' })
    },

    retry() {
        this.setData({ viewState: 'loading', errorMsg: '' })
        if (this.guard) clearTimeout(this.guard)
        this.guard = setTimeout(() => {
            if (this.data.viewState === 'loading') {
                this.setData({
                    viewState: 'error',
                    errorMsg: '等了 15 秒还没读到数据，可能是手机网络到云端不通',
                })
            }
        }, 15000)
        this.load(true)
    },
})
