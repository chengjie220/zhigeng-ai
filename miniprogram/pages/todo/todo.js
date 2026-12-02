const todos = require('../../utils/todos')
const { todayISO } = require('../../utils/format')

Page({
    data: {
        editing: false,
        todoId: '',
        title: '',
        date: '',
        time: '',
        note: '',
        remind: 'same-day',
        remindLabel: '当天早上 9:00',
        remindOptions: todos.REMIND_OPTIONS,
        noticeId: null,
        saving: false,
        // 时间选择器用，空表示未设
        timeLabel: '不设具体时间',
    },

    onLoad(query) {
        if (query.id) {
            const todo = todos.findTodo(query.id)
            if (todo) {
                this.setData({
                    editing: true,
                    todoId: todo.id,
                    title: todo.title,
                    date: todo.date,
                    time: todo.time || '',
                    note: todo.note || '',
                    remind: todo.remind || 'same-day',
                    remindLabel: this.labelOf(todo.remind),
                    noticeId: todo.noticeId || null,
                    timeLabel: todo.time || '不设具体时间',
                })
                wx.setNavigationBarTitle({ title: '编辑待办' })
                return
            }
        }

        // 新建：从通知详情带过来的，标题和日期已经预填
        const date = query.date || todayISO()
        this.setData({
            title: query.title ? decodeURIComponent(query.title) : '',
            date,
            noticeId: query.noticeId ? Number(query.noticeId) : null,
        })
        wx.setNavigationBarTitle({ title: '添加待办' })
    },

    labelOf(value) {
        const hit = todos.REMIND_OPTIONS.find((o) => o.value === value)
        return hit ? hit.label : '当天早上 9:00'
    },

    onTitleInput(e) {
        this.setData({ title: e.detail.value })
    },

    onNoteInput(e) {
        this.setData({ note: e.detail.value })
    },

    onDateChange(e) {
        this.setData({ date: e.detail.value })
    },

    onTimeChange(e) {
        const time = e.detail.value
        this.setData({ time, timeLabel: time })
    },

    clearTime() {
        this.setData({ time: '', timeLabel: '不设具体时间' })
    },

    onRemindTap(e) {
        const value = e.currentTarget.dataset.value
        this.setData({ remind: value, remindLabel: this.labelOf(value) })
    },

    async onSave() {
        const title = (this.data.title || '').trim()
        if (!title) {
            wx.showToast({ title: '先写一句要做什么', icon: 'none' })
            return
        }
        if (this.data.saving) return
        this.setData({ saving: true })

        const draft = {
            title,
            date: this.data.date,
            time: this.data.time || null,
            note: this.data.note,
            remind: this.data.remind,
            noticeId: this.data.noticeId,
        }

        let saved
        if (this.data.editing) {
            const base = todos.findTodo(this.data.todoId)
            saved = todos.saveTodo(todos.applyDraft(base, draft))
        } else {
            saved = todos.saveTodo(todos.createTodo(draft))
        }

        // 有提醒就顺手写进手机系统日历，这是关掉微信也能响的唯一方式
        if (saved.remind !== 'none') {
            const res = await todos.addToPhoneCalendar(saved)
            this.setData({ saving: false })
            if (res.ok) {
                wx.showToast({ title: '已保存并写入手机日历', icon: 'none' })
            } else {
                wx.showToast({ title: '已保存，但写入日历被拒绝', icon: 'none' })
            }
        } else {
            this.setData({ saving: false })
            wx.showToast({ title: '已保存', icon: 'none' })
        }

        setTimeout(() => wx.navigateBack(), 600)
    },

    onDelete() {
        wx.showModal({
            title: '删除这条待办',
            content: '删除后不会同步删除手机日历里已写入的日程，需要到日历 App 里手动删。',
            confirmText: '删除',
            confirmColor: '#c0392b',
            success: (r) => {
                if (!r.confirm) return
                todos.removeTodo(this.data.todoId)
                wx.showToast({ title: '已删除', icon: 'none' })
                setTimeout(() => wx.navigateBack(), 500)
            },
        })
    },
})
