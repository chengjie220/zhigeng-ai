/**
 * 云服务客户端：全局只初始化一次。
 *
 * endpoint / publishableKey 取自开通云服务时下发的 publicConfig，可以放在小程序代码里；
 * 真正的权限由服务端按 publishableKey + 数据库权限策略判定，前端不携带任何长期密钥。
 */
const { createMiniProgramWorkBuddyCloud } = require('@tencent-ai/workbuddy-cloud-sdk/miniprogram')
const { createDiagnosticWx } = require('./workbuddy-cloud-diagnostics')

const publicConfig = {
    endpoint: 'https://mp-api.app.workbuddy.host',
    publishableKey: 'wbpk_p4lltlY4rUt3troM3YJvdi_axCy8k8Ir44EptGRKKplnHTAmxpssaL9',
    workBuddyOAuthClientId: 'cb_jq6QyEPkOkJXPcpz0JxS_wbapp_p4lltlY4rUt3troM3YJvdi',
}

const cloud = createMiniProgramWorkBuddyCloud({
    endpoint: publicConfig.endpoint,
    publishableKey: publicConfig.publishableKey,
    workBuddyOAuthClientId: publicConfig.workBuddyOAuthClientId,
    wx: createDiagnosticWx(wx),
})

module.exports = { cloud, publicConfig }
