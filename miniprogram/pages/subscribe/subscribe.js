const repo = require('../../utils/notice-repo')
const subs = require('../../utils/subscriptions')
const sources = require('../../utils/sources')

Page({
    data: {
        viewState: 'loading',
        errorMsg: '',
        sources: [],
        mutedCount: 0,
        allOn: true,
        // 手动添加的关注词
        keywords: [],
        keywordInput: '',
        maxKeywords: 10,
        // 添加其他网站
        siteName: '',
        siteUrl: '',
        siteBusy: false,
        requests: [],
    },

    onLoad() {
        this.setData({ keywords: subs.readKeywords(), maxKeywords: subs.MAX_KEYWORDS })
        this.load()
        this.loadRequests()
    },

    async load() {
        const muted = subs.readMuted()
        this.setData({ viewState: 'loading' })
        const res = await repo.fetchSources()
        if (res.error) {
            this.setData({ viewState: 'error', errorMsg: res.error })
            return
        }
        // 默认全勾：只有明确被取消过的才不勾
        const sources = res.list.map((s) => ({
            name: s.name,
            count: s.count,
            short: this.shorten(s.name),
            on: muted.indexOf(s.name) < 0,
        }))
        this.setData({
            viewState: 'ready',
            sources,
            mutedCount: sources.filter((s) => !s.on).length,
            allOn: sources.every((s) => s.on),
        })
    },

    /** 「创新创业学院 · 双创通知」→「创新创业学院」，列表更好扫 */
    shorten(name) {
        const parts = String(name).split('·')
        return (parts[0] || name).trim()
    },

    toggle(e) {
        const name = e.currentTarget.dataset.name
        const sources = this.data.sources.map((s) =>
            s.name === name ? Object.assign({}, s, { on: !s.on }) : s
        )
        this.commit(sources)
    },

    selectAll() {
        this.commit(this.data.sources.map((s) => Object.assign({}, s, { on: true })))
    },

    selectNone() {
        this.commit(this.data.sources.map((s) => Object.assign({}, s, { on: false })))
    },

    /** 存的是「没勾的」：以后学校新增来源，默认就是订阅状态 */
    commit(sources) {
        const muted = sources.filter((s) => !s.on).map((s) => s.name)
        subs.writeMuted(muted)
        this.setData({
            sources,
            mutedCount: muted.length,
            allOn: muted.length === 0,
        })
    },

    retry() {
        this.load()
    },

    // ---------------- 手动添加关注词 ----------------

    onKeywordInput(e) {
        this.setData({ keywordInput: e.detail.value })
    },

    addKeyword() {
        const res = subs.addKeyword(this.data.keywordInput)
        if (!res.added) {
            const msg =
                res.reason === 'empty' ? '写个词再添加'
                    : res.reason === 'exists' ? '这个词已经加过了'
                        : res.reason === 'full' ? '最多加 ' + this.data.maxKeywords + ' 个'
                            : '没能添加'
            wx.showToast({ title: msg, icon: 'none' })
            return
        }
        this.setData({ keywords: res.list, keywordInput: '' })
        wx.showToast({ title: '已添加', icon: 'none' })
    },

    removeKeyword(e) {
        const kw = e.currentTarget.dataset.kw
        this.setData({ keywords: subs.removeKeyword(kw) })
    },

    // ---------------- 添加其他网站 ----------------

    onSiteNameInput(e) {
        this.setData({ siteName: e.detail.value })
    },

    onSiteUrlInput(e) {
        this.setData({ siteUrl: e.detail.value })
    },

    async loadRequests() {
        const res = await sources.listRequests()
        if (res.error) return
        this.setData({
            requests: res.list.map((r) => ({
                id: r.id,
                name: r.name,
                url: r.url,
                statusText: sources.statusText(r.status),
                done: r.status === 'done',
                failed: r.status === 'failed',
            })),
        })
    },

    async submitSite() {
        if (this.data.siteBusy) return
        this.setData({ siteBusy: true })
        const res = await sources.submitRequest(this.data.siteName, this.data.siteUrl)
        this.setData({ siteBusy: false })
        if (!res.ok) {
            wx.showToast({ title: res.reason, icon: 'none', duration: 2500 })
            return
        }
        this.setData({ siteName: '', siteUrl: '' })
        wx.showToast({ title: '已提交，等待接入', icon: 'none' })
        this.loadRequests()
    },

    copyTip() {
        wx.showModal({
            title: '要填哪种网址',
            content: '填「通知列表页」的地址，不是某篇通知的地址。判断方法：打开后能看到一排标题链接，点进去才是正文。比如 xxx.edu.cn/tzgg.htm 这种。',
            showCancel: false,
            confirmText: '知道了',
        })
    },
})
