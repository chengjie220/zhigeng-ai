const { todayISO } = require('./utils/format')

App({
    globalData: {
        appName: '知更AI · 校园机会雷达',
        /** 详情页与列表页之间传递已加载的数据，省一次云端往返 */
        cache: {},
        today: todayISO(),
    },

    onLaunch() {
        this.globalData.today = todayISO()
    },
})
