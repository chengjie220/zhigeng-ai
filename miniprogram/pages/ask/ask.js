const { cloud } = require('../../utils/cloud')
const ask = require('../../utils/ask')

Page({
    data: {
        messages: [],
        question: '',
        asking: false,
        modelReady: false,
        modelError: '',
        tips: ['最近有什么竞赛可以报名', '这周有什么截止的事', '有没有关于创新创业的通知'],
    },

    onLoad() {
        this.model = null
        this.initModel()
    },

    async initModel() {
        try {
            const models = await cloud.llm.models.list()
            const usable = (models || []).filter((m) => m.disabled !== true)
            if (!usable.length) {
                this.setData({ modelError: '当前没有可用的模型' })
                return
            }
            this.model = usable[0]
            this.setData({ modelReady: true })
        } catch (e) {
            this.setData({ modelError: '模型服务暂时连不上：' + (e.message || '未知错误') })
        }
    },

    onInput(e) {
        this.setData({ question: e.detail.value })
    },

    onTipTap(e) {
        const text = e.currentTarget.dataset.text
        this.setData({ question: text })
        this.onSend()
    },

    patchAssistant(index, text, thinking, citations) {
        const update = {}
        update['messages[' + index + '].text'] = text
        update['messages[' + index + '].thinking'] = !!thinking
        if (citations) update['messages[' + index + '].citations'] = citations
        this.setData(update)
    },

    async onSend() {
        const q = (this.data.question || '').trim()
        if (!q) return
        if (this.data.asking) {
            wx.showToast({ title: '正在回答上一个问题', icon: 'none' })
            return
        }
        if (!this.model) {
            wx.showToast({ title: this.data.modelError || '模型还没就绪', icon: 'none' })
            return
        }

        const messages = this.data.messages.concat([{ role: 'user', text: q }])
        const index = messages.length
        messages.push({ role: 'assistant', text: '', thinking: true, citations: [] })
        this.setData({ messages, question: '', asking: true })

        // 先检索，再让模型只在检索到的材料里找答案
        const found = await ask.searchNotices(q)
        if (!found.list.length) {
            this.patchAssistant(index, '云端暂时没检索到相关通知，换个说法试试。', false, [])
            this.setData({ asking: false })
            return
        }

        const citations = found.list.map(ask.toCitation)
        let acc = ''
        let lastFlush = 0

        try {
            const stream = cloud.llm.chat.completions.create({
                model: this.model.id,
                messages: ask.buildMessages(q, found.list),
                stream: true,
            })
            const iterator = stream[Symbol.asyncIterator]()
            while (true) {
                const step = await iterator.next()
                if (step.done) break
                const chunk = step.value
                const delta = chunk && chunk.choices && chunk.choices[0] && chunk.choices[0].delta
                if (delta && delta.content) {
                    acc += delta.content
                    const now = Date.now()
                    // 流式渲染节流，避免每来一个字就 setData
                    if (now - lastFlush > 80) {
                        lastFlush = now
                        this.patchAssistant(index, acc, true)
                    }
                }
            }
            this.patchAssistant(index, acc || '没有生成内容，换个问法试试。', false, citations)
        } catch (e) {
            const msg = (e && e.error && e.error.message) || (e && e.message) || '请求失败'
            this.patchAssistant(index, acc ? acc + '\n\n（回答中断：' + msg + '）' : '回答失败：' + msg, false, citations)
        }

        this.setData({ asking: false })
    },

    openCitation(e) {
        const id = e.currentTarget.dataset.id
        if (id) wx.navigateTo({ url: '/pages/detail/detail?id=' + id })
    },

    clearChat() {
        this.setData({ messages: [] })
    },
})
