const repo = require('../../utils/notice-repo')
const favorites = require('../../utils/favorites')

Page({
    data: {
        viewState: 'loading',
        notice: null,
        errorMsg: '',
        favored: false,
        bodyLength: 0,
    },

    onLoad(query) {
        this.noticeId = Number(query.id)
        this.setData({ favored: favorites.has(this.noticeId) })
        this.load()
    },

    async load() {
        this.setData({ viewState: 'loading' })
        const res = await repo.fetchDetail(this.noticeId)
        if (res.error || !res.notice) {
            this.setData({ viewState: 'error', errorMsg: res.error || '加载失败' })
            return
        }
        this.setData({
            viewState: 'ready',
            notice: res.notice,
            bodyLength: (res.notice.bodyText || '').length,
        })
        wx.setNavigationBarTitle({ title: res.notice.category || '通知详情' })
    },

    toggleFav() {
        const notice = this.data.notice
        if (!notice) return
        const now = favorites.toggle(notice)
        this.setData({ favored: now })
        wx.showToast({ title: now ? '已收藏' : '已取消收藏', icon: 'none' })
    },

    copyLink() {
        const url = this.data.notice && this.data.notice.originalUrl
        if (!url) {
            wx.showToast({ title: '这条没有原文链接', icon: 'none' })
            return
        }
        wx.setClipboardData({
            data: url,
            success: () => wx.showToast({ title: '链接已复制，去浏览器打开', icon: 'none' }),
        })
    },

    /** 带着标题和截止日期跳到待办页，省得用户再抄一遍 */
    addTodo() {
        const n = this.data.notice
        if (!n) return
        const date = n.deadlineDate || require('../../utils/format').todayISO()
        const url =
            '/pages/todo/todo?noticeId=' + n.id +
            '&date=' + date +
            '&title=' + encodeURIComponent(n.title)
        wx.navigateTo({ url })
    },

    retry() {
        this.load()
    },

    onShareAppMessage() {
        const n = this.data.notice
        return {
            title: n ? n.title : '校园机会雷达',
            path: n ? '/pages/detail/detail?id=' + n.id : '/pages/index/index',
        }
    },
})
