const favorites = require('../../utils/favorites')
const repo = require('../../utils/notice-repo')
const todoStore = require('../../utils/todos')
const { todayISO } = require('../../utils/format')

Page({
    data: {
        favs: [],
        total: 0,
        updatedText: '',
        // 待办统计
        todoOpen: 0,
        todoDone: 0,
        todoList: [],
        today: '',
    },

    onShow() {
        this.setData({ favs: favorites.list(), today: todayISO() })
        this.loadStats()
        this.loadTodos()
    },

    async loadStats() {
        const res = await repo.fetchStats()
        this.setData({ total: res.total })
    },

    loadTodos() {
        const all = todoStore.readTodos()
        const sorted = todoStore.sortTodos(all)
        const open = sorted.filter((t) => !t.done)
        const today = todayISO()
        const list = open.slice(0, 6).map((t) => ({
            id: t.id,
            title: t.title,
            date: t.date,
            time: t.time,
            overdue: t.date < today,
            dateText: this.friendlyDate(t.date, today),
        }))
        this.setData({
            todoOpen: open.length,
            todoDone: all.filter((t) => t.done).length,
            todoList: list,
        })
    },

    friendlyDate(iso, today) {
        if (iso === today) return '今天'
        const d = new Date(iso + 'T00:00:00')
        const t = new Date(today + 'T00:00:00')
        const diff = Math.round((d.getTime() - t.getTime()) / 86400000)
        if (diff === 1) return '明天'
        if (diff === -1) return '昨天'
        if (diff < 0) return '已过期'
        return iso.slice(5).replace('-', '月') + '日'
    },

    openDetail(e) {
        wx.navigateTo({ url: '/pages/detail/detail?id=' + e.currentTarget.dataset.id })
    },

    openTodo(e) {
        wx.navigateTo({ url: '/pages/todo/todo?id=' + e.currentTarget.dataset.id })
    },

    addTodo() {
        wx.navigateTo({ url: '/pages/todo/todo?date=' + todayISO() })
    },

    goCalendar() {
        wx.switchTab({ url: '/pages/calendar/calendar' })
    },

    goAsk() {
        wx.navigateTo({ url: '/pages/ask/ask' })
    },

    goSubscribe() {
        wx.navigateTo({ url: '/pages/subscribe/subscribe' })
    },

    removeFav(e) {
        const id = e.currentTarget.dataset.id
        wx.showModal({
            title: '取消收藏',
            content: '从收藏里移除这条？',
            confirmColor: '#2e7d60',
            success: (res) => {
                if (!res.confirm) return
                favorites.remove(id)
                this.setData({ favs: favorites.list() })
            },
        })
    },

    goIndex() {
        wx.switchTab({ url: '/pages/index/index' })
    },

    copySource() {
        wx.setClipboardData({
            data: '成都大学官网 · 通知公告 / 创新创业学院 / 共青团成都大学委员会',
            success: () => wx.showToast({ title: '已复制', icon: 'none' }),
        })
    },
})
