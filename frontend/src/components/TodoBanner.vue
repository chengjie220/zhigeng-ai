<script setup lang="ts">
import { ref } from 'vue'
import { useRouter } from 'vue-router'
import { useTodoReminders } from '@/composables/useTodos'
import { toISODate } from '@/utils/weekGrid'

const router = useRouter()
const { bannerItems, bannerVisible, muteToday } = useTodoReminders()

const todayISO = toISODate(new Date())
const collapsed = ref(false)

function isOverdue(date: string): boolean {
  return date < todayISO
}

function goCalendar(): void {
  router.push('/week')
}
</script>

<template>
  <div v-if="bannerVisible" class="todo-banner">
    <div class="tb-main">
      <span class="tb-icon" aria-hidden="true">✓</span>
      <div class="tb-text">
        <button type="button" class="tb-title" @click="collapsed = !collapsed">
          今天有 {{ bannerItems.length }} 件要办
          <span class="tb-caret">{{ collapsed ? '展开' : '收起' }}</span>
        </button>
        <ul v-if="!collapsed" class="tb-list">
          <li v-for="t in bannerItems" :key="t.id">
            <span class="tb-when" :class="{ overdue: isOverdue(t.date) }">
              {{ isOverdue(t.date) ? '已逾期' : t.time || '今天' }}
            </span>
            <span class="tb-name">{{ t.title }}</span>
          </li>
        </ul>
      </div>
    </div>
    <div class="tb-actions">
      <el-button size="small" @click="goCalendar">去日历</el-button>
      <el-button size="small" text @click="muteToday">今天不再提示</el-button>
    </div>
  </div>
</template>

<style scoped>
.todo-banner {
  display: flex;
  align-items: flex-start;
  gap: 12px;
  padding: 10px 20px;
  background: rgba(46, 125, 96, 0.09);
  border-bottom: 1px solid rgba(46, 125, 96, 0.18);
}
.tb-main {
  flex: 1;
  display: flex;
  gap: 10px;
  min-width: 0;
}
.tb-icon {
  width: 20px;
  height: 20px;
  flex: none;
  border-radius: 50%;
  background: #2e7d60;
  color: #fff;
  font-size: 12px;
  line-height: 20px;
  text-align: center;
}
.tb-text {
  min-width: 0;
}
.tb-title {
  border: none;
  background: none;
  padding: 0;
  font: inherit;
  font-size: 13.5px;
  font-weight: 600;
  color: #1f5c47;
  cursor: pointer;
}
.tb-caret {
  margin-left: 6px;
  font-weight: 400;
  font-size: 12px;
  color: var(--zg-text-secondary, #7a8794);
}
.tb-list {
  margin: 6px 0 0;
  padding: 0;
  list-style: none;
  display: flex;
  flex-direction: column;
  gap: 3px;
}
.tb-list li {
  display: flex;
  gap: 8px;
  font-size: 12.5px;
  color: var(--zg-text, #2b3440);
}
.tb-when {
  flex: none;
  min-width: 44px;
  color: #2e7d60;
  font-variant-numeric: tabular-nums;
}
.tb-when.overdue {
  color: #c0392b;
  font-weight: 600;
}
.tb-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.tb-actions {
  display: flex;
  align-items: center;
  gap: 4px;
  flex: none;
}
@media (max-width: 640px) {
  .todo-banner {
    flex-direction: column;
    padding: 10px 14px;
  }
  .tb-actions {
    align-self: flex-end;
  }
}
</style>
