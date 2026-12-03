<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { checkWechatNow, getPushes, markPushesRead } from '@/api/push'
import type { PushEventItem } from '@/types/notice'

const route = useRoute()
const router = useRouter()
const menuOpen = ref(false)
const popoverVisible = ref(false)
const pushes = ref<PushEventItem[]>([])
const checking = ref(false)
const unread = computed(() => pushes.value.filter((p) => !p.is_read).length)
let timer: number | undefined

function closeMenu() {
  menuOpen.value = false
}

async function loadPushes() {
  try {
    pushes.value = await getPushes()
  } catch {
    // 铃铛是辅助功能，接口暂时不可用不影响主页面
  }
}

async function onPopoverShow() {
  await loadPushes()
  if (unread.value) {
    await markPushesRead()
    pushes.value = pushes.value.map((p) => ({ ...p, is_read: true }))
  }
}

async function runCheck() {
  checking.value = true
  try {
    const result = await checkWechatNow()
    await loadPushes()
    ElMessage.success(result.new ? `发现 ${result.new} 条新推文` : '已检查，暂无新推文')
  } catch {
    ElMessage.warning('检查失败，请稍后重试')
  } finally {
    checking.value = false
  }
}

function openPush(push: PushEventItem) {
  popoverVisible.value = false
  if (push.notice_id) router.push(`/notice/${push.notice_id}`)
}

onMounted(() => {
  void loadPushes()
  timer = window.setInterval(() => void loadPushes(), 30000)
})

onUnmounted(() => {
  if (timer) window.clearInterval(timer)
})
</script>

<template>
  <header class="app-header">
    <div class="zg-container header-inner">
      <router-link to="/" class="brand" @click="closeMenu">
        <span class="brand-logo" aria-hidden="true">🐦</span>
        <span class="brand-name">知更 AI</span>
        <span class="brand-sub">校园机会雷达</span>
      </router-link>

      <el-popover
        v-model:visible="popoverVisible"
        placement="bottom-end"
        :width="320"
        trigger="click"
        @show="onPopoverShow"
      >
        <template #reference>
          <button class="push-bell" type="button" aria-label="查看新推文推送">
            <span aria-hidden="true">🔔</span>
            <i v-if="unread" class="push-badge">{{ unread > 9 ? '9+' : unread }}</i>
          </button>
        </template>
        <div class="push-panel">
          <div class="push-panel-head">
            <strong>新推文推送</strong>
            <el-button link type="primary" size="small" :loading="checking" @click="runCheck">
              立即检查
            </el-button>
          </div>
          <div v-if="!pushes.length" class="push-empty">
            暂无推送。订阅公众号后，发现新推文会提醒你。
          </div>
          <template v-else>
            <button
              v-for="push in pushes"
              :key="push.id"
              type="button"
              class="push-item"
              @click="openPush(push)"
            >
              <span class="push-title">{{ push.title }}</span>
              <span class="push-meta">{{ push.message }} · {{ push.created_at }}</span>
            </button>
          </template>
        </div>
      </el-popover>

      <button
        class="menu-toggle"
        type="button"
        :aria-expanded="menuOpen"
        aria-label="打开导航菜单"
        @click="menuOpen = !menuOpen"
      >
        <span class="bar" />
        <span class="bar" />
        <span class="bar" />
      </button>

      <nav class="nav" :class="{ open: menuOpen }">
        <router-link to="/" :class="{ active: route.path === '/' || route.path.startsWith('/category/') }" @click="closeMenu">
          分类首页
        </router-link>
        <router-link to="/notices" :class="{ active: route.path === '/notices' }" @click="closeMenu">
          全部通知
        </router-link>
        <router-link to="/week" :class="{ active: route.path === '/week' }" @click="closeMenu">
          本周日历
        </router-link>
        <router-link to="/favorites" :class="{ active: route.path === '/favorites' }" @click="closeMenu">
          我的收藏
        </router-link>
        <router-link to="/sources" :class="{ active: route.path === '/sources' }" @click="closeMenu">
          信息源管理
        </router-link>
        <router-link to="/about" :class="{ active: route.path === '/about' }" @click="closeMenu">
          关于项目
        </router-link>
      </nav>
    </div>
  </header>
</template>

<style scoped>
.app-header {
  position: sticky;
  top: 0;
  z-index: 100;
  background: rgba(255, 255, 255, 0.92);
  backdrop-filter: blur(8px);
  border-bottom: 1px solid var(--zg-border);
}
.header-inner {
  display: flex;
  align-items: center;
  justify-content: space-between;
  height: 60px;
}
.brand {
  display: flex;
  align-items: baseline;
  gap: 8px;
  text-decoration: none;
  color: var(--zg-text);
}
.brand:hover {
  text-decoration: none;
}
.brand-logo {
  font-size: 22px;
}
.brand-name {
  font-size: 19px;
  font-weight: 800;
  letter-spacing: 0.5px;
}
.brand-sub {
  font-size: 12px;
  color: var(--zg-text-secondary);
}
.nav {
  display: flex;
  gap: 6px;
}
.nav a {
  padding: 7px 14px;
  border-radius: 8px;
  color: var(--zg-text-secondary);
  font-size: 14px;
  text-decoration: none;
}
.nav a:hover {
  background: var(--zg-primary-light);
  color: var(--zg-primary);
  text-decoration: none;
}
.nav a.active {
  background: var(--zg-primary);
  color: #fff;
}
.push-bell {
  position: relative;
  border: none;
  background: transparent;
  font-size: 19px;
  line-height: 1;
  cursor: pointer;
  padding: 6px 10px;
  border-radius: 8px;
}
.push-bell:hover {
  background: var(--zg-primary-light);
}
.push-badge {
  position: absolute;
  top: 0;
  right: 0;
  min-width: 16px;
  height: 16px;
  padding: 0 4px;
  border-radius: 999px;
  background: var(--zg-danger);
  color: #fff;
  font-size: 10px;
  font-style: normal;
  line-height: 16px;
  text-align: center;
}
.push-panel {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.push-panel-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 6px;
}
.push-empty {
  padding: 18px 4px;
  text-align: center;
  color: var(--zg-text-secondary);
  font-size: 13px;
}
.push-item {
  display: flex;
  flex-direction: column;
  gap: 3px;
  width: 100%;
  padding: 9px 10px;
  border: none;
  border-radius: 8px;
  background: transparent;
  text-align: left;
  cursor: pointer;
  font: inherit;
  color: var(--zg-text);
}
.push-item:hover {
  background: var(--zg-primary-light);
}
.push-title {
  font-size: 13.5px;
  font-weight: 600;
  line-height: 1.4;
}
.push-meta {
  font-size: 11.5px;
  color: var(--zg-text-secondary);
}
.menu-toggle {
  display: none;
  flex-direction: column;
  justify-content: center;
  gap: 5px;
  width: 40px;
  height: 40px;
  border: none;
  background: transparent;
  cursor: pointer;
  padding: 8px;
}
.menu-toggle .bar {
  display: block;
  height: 2px;
  width: 100%;
  background: var(--zg-text);
  border-radius: 2px;
}

@media (max-width: 720px) {
  .brand-sub {
    display: none;
  }
  .menu-toggle {
    display: flex;
  }
  .nav {
    position: absolute;
    top: 60px;
    left: 0;
    right: 0;
    flex-direction: column;
    background: #fff;
    border-bottom: 1px solid var(--zg-border);
    padding: 8px 14px 14px;
    display: none;
  }
  .nav.open {
    display: flex;
  }
  .nav a {
    padding: 12px 14px;
    border-radius: 10px;
  }
}
</style>
