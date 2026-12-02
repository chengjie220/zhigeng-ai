const repo = require('../../utils/notice-repo')
const todoStore = require('../../utils/todos')
const { dayInfoOf, todayHeadline } = require('../../utils/festivals')
const { isoOf, startOfWeek, addDays, WEEKDAY, todayISO } = require('../../utils/format')

Page({
    data: {
        viewState: 'loading',
        headline: '',
        rangeLabel: '',
        days: [],
        weekFestivals: [],
        errorMsg: '',
        isCurrentWeek: true,
        weekTodoTotal: 0,
        weekTodoDone: 0,
        weekNoticeTotal: 0,
        syncing: false,
    },

    onLoad() {
        this.monday = startOfWeek(new Date())
        this.setData({ headline: todayHeadline(new Date()) })
    },

    // onLoad 之后必然触发 onShow，加载只放在这里，避免首次进入请求两次
    onShow() {
        if (this.monday) this.load()
    },

    onPullDownRefresh() {
        this.load().then(() => wx.stopPullDownRefresh())
    },

    async load() {
        const start = this.monday
        const end = addDays(start, 6)
        const startISO = isoOf(start)
        const endISO = isoOf(end)

        this.setData({
            rangeLabel: this.formatRange(start, end),
            isCurrentWeek: isoOf(startOfWeek(new Date())) === startISO,
            viewState: this.data.days.length ? 'ready' : 'loading',
        })

        const allTodos = todoStore.readTodos()
        const res = await repo.fetchByRange(startISO, endISO)
        if (res.error) {
            this.setData({ viewState: this.data.days.length ? 'ready' : 'error', errorMsg: res.error })
            return
        }

        // 通知按截止日分桶
        const noticeBuckets = {}
        res.list.forEach((item) => {
            const key = item.deadlineDate
            if (!noticeBuckets[key]) noticeBuckets[key] = []
            noticeBuckets[key].push(item)
        })

        // 待办按日期分桶，同天有钟点的排前面
        const todoBuckets = {}
        todoStore
            .sortTodos(todoStore.todosInRange(allTodos, startISO, endISO))
            .forEach((t) => {
                if (!todoBuckets[t.date]) todoBuckets[t.date] = []
                todoBuckets[t.date].push(t)
            })

        const today = todayISO()
        const festivals = []
        const days = []
        let todoTotal = 0
        let todoDone = 0
        let noticeTotal = 0

        for (let i = 0; i < 7; i += 1) {
            const d = addDays(start, i)
            const iso = isoOf(d)
            const info = dayInfoOf(iso)
            const primary = info.marks[0] || null
            if (primary && primary.kind === 'holiday' && festivals.indexOf(primary.name) < 0) {
                festivals.push(primary.name)
            }
            const dayTodos = todoBuckets[iso] || []
            const dayNotices = noticeBuckets[iso] || []
            todoTotal += dayTodos.length
            todoDone += dayTodos.filter((t) => t.done).length
            noticeTotal += dayNotices.length

            days.push({
                date: iso,
                weekday: WEEKDAY[i],
                dayNum: d.getDate(),
                lunar: info.lunar,
                mark: primary ? primary.name : '',
                markKind: primary ? primary.kind : '',
                isToday: iso === today,
                isPast: iso < today,
                todos: dayTodos,
                items: dayNotices,
                isEmpty: dayTodos.length === 0 && dayNotices.length === 0,
            })
        }

        this.setData({
            viewState: 'ready',
            days,
            weekFestivals: festivals,
            weekTodoTotal: todoTotal,
            weekTodoDone: todoDone,
            weekNoticeTotal: noticeTotal,
        })
    },

    formatRange(start, end) {
        const sm = start.getMonth() + 1
        const em = end.getMonth() + 1
        if (sm === em) return sm + '月' + start.getDate() + '日 — ' + end.getDate() + '日'
        return sm + '月' + start.getDate() + '日 — ' + em + '月' + end.getDate() + '日'
    },

    goWeek(e) {
        const offset = Number(e.currentTarget.dataset.offset)
        this.monday = addDays(this.monday, offset * 7)
        this.load()
    },

    goToday() {
        this.monday = startOfWeek(new Date())
        this.load()
    },

    openDetail(e) {
        wx.navigateTo({ url: '/pages/detail/detail?id=' + e.currentTarget.dataset.id })
    },

    // ---------------- 待办 ----------------

    addTodo(e) {
        const date = (e.currentTarget.dataset && e.currentTarget.dataset.date) || todayISO()
        wx.navigateTo({ url: '/pages/todo/todo?date=' + date })
    },

    openTodo(e) {
        wx.navigateTo({ url: '/pages/todo/todo?id=' + e.currentTarget.dataset.todoid })
    },

    /** 勾选完成，只更新这一条，不整页重载 */
    toggleTodo(e) {
        const id = e.currentTarget.dataset.todoid
        const updated = todoStore.toggleDone(id)
        if (!updated) return
        const days = this.data.days.map((d) => {
            if (d.date !== updated.date) return d
            const todos = d.todos.map((t) => (t.id === id ? updated : t))
            return Object.assign({}, d, { todos })
        })
        const weekTodoDone = days.reduce((n, d) => n + d.todos.filter((t) => t.done).length, 0)
        this.setData({ days, weekTodoDone })
        wx.vibrateShort && wx.vibrateShort({ type: 'light' })
    },

    /** 把本周所有事写进手机系统日历，由系统负责提醒 */
    async syncWeek() {
        if (this.data.syncing) return
        const events = []
        this.data.days.forEach((d) => {
            d.todos.forEach((t) => {
                events.push({ date: d.date, time: t.time, title: t.title, label: t.done ? '已完成' : '待办', source: '我的待办' })
            })
            d.items.forEach((n) => {
                events.push({ date: d.date, time: n.deadlineTime, title: n.title, label: '截止', source: n.source })
            })
        })
        if (!events.length) {
            wx.showToast({ title: '这周没有要提醒的事', icon: 'none' })
            return
        }
        const ok = await new Promise((resolve) => {
            wx.showModal({
                title: '写入手机日历',
                content: '将把这周 ' + events.length + ' 件事写入手机系统日历，到点由系统提醒。微信本身不会推送。',
                confirmText: '写入',
                success: (r) => resolve(!!r.confirm),
                fail: () => resolve(false),
            })
        })
        if (!ok) return

        this.setData({ syncing: true })
        wx.showLoading({ title: '正在写入', mask: true })
        const res = await todoStore.addWeekToPhoneCalendar(events)
        wx.hideLoading()
        this.setData({ syncing: false })
        wx.showToast({
            title: res.fail ? '写入 ' + res.ok + ' 条，失败 ' + res.fail : '已写入 ' + res.ok + ' 条',
            icon: 'none',
        })
    },

    retry() {
        this.load()
    },
})
