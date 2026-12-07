<script setup lang="ts">
import { computed, nextTick, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { getMonthEvents, getWeekEvents } from '@/api/calendar'
import { getNotices } from '@/api/notices'
import AppIcon from '@/components/AppIcon.vue'
import TodoDialog from '@/components/TodoDialog.vue'
import { useTodos, useTodoReminders } from '@/composables/useTodos'
import type { CalendarEvent, WeekDay } from '@/types/calendar'
import type { NoticeItem } from '@/types/notice'
import type { RemindKind, Todo } from '@/types/todo'
import { deadlineLabel, formatDate } from '@/utils/date'
import { dayInfoOf, todayHeadline } from '@/utils/festivals'
import { subscribedSourceFilter } from '@/utils/sourcePrefs'
import { buildIcs, icsFileName, toCalendarEvents, todosInRange } from '@/utils/todos'
import {
  buildMonthDays,
  buildWeekDays,
  isSameWeek,
  monthLabel,
  shiftMonth,
  shiftWeek,
  startOfMonth,
  startOfWeek,
  toISODate,
  WEEKDAY_LABELS,
  weekRangeLabel,
} from '@/utils/weekGrid'
import type { MonthDay } from '@/utils/weekGrid'

const router = useRouter()
const loading = ref(true)
const error = ref('')
const events = ref<CalendarEvent[]>([])
const noticeCount = ref(0)
const disclaimer = ref('')
const monday = ref(startOfWeek())
/** 下周以后最近的几条，本周内容稀疏时页面不至于空着 */
const upcoming = ref<NoticeItem[]>([])

const { todos, add, update, remove, toggleDone } = useTodos()
const { supported: notifySupported, permission, enableNotifications } = useTodoReminders()

/** 当前展示周的起止日期（周一 ~ 周日） */
const weekRange = computed(() => {
  const end = new Date(monday.value)
  end.setDate(end.getDate() + 6)
  return { start: toISODate(monday.value), end: toISODate(end) }
})

/** 只取本周的待办：别把下周、上月的待办算进本周小结 */
const weekTodos = computed(() => todosInRange(todos.value, weekRange.value.start, weekRange.value.end))

/** 通知事件 + 本周本地待办，交给同一套分桶与排序 */
const calendarEvents = computed<CalendarEvent[]>(() => [
  ...events.value,
  ...toCalendarEvents(weekTodos.value),
])

const days = computed<WeekDay[]>(() => buildWeekDays(monday.value, calendarEvents.value))
const weekLabel = computed(() => weekRangeLabel(monday.value))
const isCurrentWeek = computed(() => isSameWeek(monday.value, new Date()))

// ---------------- 月视图 ----------------

type CalendarMode = 'week' | 'month'
const mode = ref<CalendarMode>('week')
/** 当前显示月的任意一天（固定为 1 号，避免 31 号跨月溢出） */
const monthAnchor = ref(startOfMonth(new Date()))
const monthEvents = ref<CalendarEvent[]>([])
const monthLoading = ref(false)
const selectedDate = ref(toISODate(new Date()))

const monthRange = computed(() => {
  const first = startOfMonth(monthAnchor.value)
  const last = new Date(first.getFullYear(), first.getMonth() + 1, 0)
  return { start: toISODate(first), end: toISODate(last) }
})

/** 当月本地待办：只看这个月，别把别的月算进来 */
const monthTodos = computed(() =>
  todosInRange(todos.value, monthRange.value.start, monthRange.value.end),
)

const monthAllEvents = computed<CalendarEvent[]>(() => [
  ...monthEvents.value,
  ...toCalendarEvents(monthTodos.value),
])

const monthDays = computed<MonthDay[]>(() =>
  buildMonthDays(monthAnchor.value, monthAllEvents.value),
)

/** 每格补上农历与节日，鼠标悬停能看到 */
const monthCells = computed(() => monthDays.value.map((d) => ({ ...d, info: dayInfoOf(d.date) })))

const monthLabelText = computed(() => monthLabel(monthAnchor.value))
const isCurrentMonth = computed(
  () => startOfMonth(monthAnchor.value).getTime() === startOfMonth(new Date()).getTime(),
)
const selectedDay = computed(
  () => monthCells.value.find((d) => d.date === selectedDate.value) ?? null,
)
const monthStats = computed(() => ({
  deadline: monthAllEvents.value.filter((e) => e.kind === 'deadline').length,
  event: monthAllEvents.value.filter((e) => e.kind === 'event').length,
  todo: monthAllEvents.value.filter((e) => e.kind === 'todo' && !e.done).length,
  days: monthDays.value.filter((d) => d.inMonth && d.events.length > 0).length,
}))

function setMode(next: CalendarMode) {
  mode.value = next
  if (next === 'month') void loadMonth()
}

async function loadMonth() {
  monthLoading.value = true
  try {
    monthEvents.value = await getMonthEvents(toISODate(monthAnchor.value))
  } catch {
    monthEvents.value = []
  } finally {
    monthLoading.value = false
  }
}

function goMonth(step: number) {
  monthAnchor.value = shiftMonth(monthAnchor.value, step)
  selectedDate.value = toISODate(startOfMonth(monthAnchor.value))
  void loadMonth()
}

function goThisMonth() {
  const now = new Date()
  monthAnchor.value = startOfMonth(now)
  selectedDate.value = toISODate(now)
  void loadMonth()
}

function pickDay(day: { date: string }) {
  selectedDate.value = day.date
  // 清单在网格下方，点完顺手带过去，否则看着像没反应
  void nextTick(() => {
    document.querySelector('.month-day-panel')?.scrollIntoView({ behavior: 'smooth', block: 'nearest' })
  })
}

/** 每一列带上节日/节气与农历，列头就能自己说话 */
const daysWithMarks = computed(() =>
  days.value.map((day) => {
    const info = dayInfoOf(day.date)
    return { ...day, lunar: info.lunar, marks: info.marks, primary: info.marks[0] }
  }),
)

/** 页头那句「今天是什么日子」 */
const headline = computed(() => todayHeadline(new Date()))

/** 本周会过的节（节气不占这句，避免每周都跳出来） */
const weekFestivals = computed(() => {
  const names: string[] = []
  for (const day of daysWithMarks.value) {
    for (const mark of day.marks) {
      if (mark.kind === 'holiday' && !names.includes(mark.name)) names.push(mark.name)
    }
  }
  return names
})

const deadlineCount = computed(() => calendarEvents.value.filter((e) => e.kind === 'deadline').length)
const eventCount = computed(() => calendarEvents.value.filter((e) => e.kind === 'event').length)
const todoCount = computed(() => calendarEvents.value.filter((e) => e.kind === 'todo' && !e.done).length)
const doneCount = computed(() => calendarEvents.value.filter((e) => e.kind === 'todo' && e.done).length)

/** 有事件的活跃日数，用于小结 */
const activeDays = computed(() => days.value.filter((d) => d.events.length > 0).length)

// ---------------- 待办 ----------------

const dialogVisible = ref(false)
const editingTodo = ref<Todo | null>(null)
const dialogDate = ref(toISODate(new Date()))

function openCreate(date: string) {
  editingTodo.value = null
  dialogDate.value = date
  dialogVisible.value = true
}

function openEdit(todoId: string) {
  const target = todos.value.find((t) => t.id === todoId)
  if (!target) return
  editingTodo.value = target
  dialogDate.value = target.date
  dialogVisible.value = true
}

function onSaveTodo(payload: {
  title: string
  date: string
  time: string | null
  note: string
  remind: RemindKind
  remindAt: string | null
  noticeId?: number
}) {
  if (editingTodo.value) {
    update(editingTodo.value.id, payload)
    ElMessage.success('待办已更新')
  } else {
    add(payload)
    ElMessage.success('已添加到日历')
  }
  editingTodo.value = null
}

function onRemoveTodo(id: string) {
  remove(id)
  editingTodo.value = null
  ElMessage.success('待办已删除')
}

function onEventClick(e: CalendarEvent) {
  if (e.kind === 'todo' && e.todo_id) {
    openEdit(e.todo_id)
    return
  }
  if (e.notice_id) router.push(`/notice/${e.notice_id}`)
}

function onToggleDone(e: CalendarEvent) {
  if (e.todo_id) toggleDone(e.todo_id)
}

async function onToggleNotify() {
  if (!notifySupported) {
    ElMessage.warning('当前浏览器不支持系统通知，可以先看页面顶部的提醒条')
    return
  }
  const ok = await enableNotifications()
  ElMessage[ok ? 'success' : 'warning'](
    ok ? '已开启浏览器通知，页面打开时会到点提醒' : '通知权限未开启，仍可在页面内看到提醒',
  )
}

/** 导出当前周：关掉网页也能被提醒的唯一可靠路径 */
function exportIcs() {
  if (calendarEvents.value.length === 0) {
    ElMessage.warning('这一周还没有可导出的内容')
    return
  }
  const content = buildIcs(calendarEvents.value)
  const blob = new Blob([content], { type: 'text/calendar;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = icsFileName(toISODate(monday.value))
  link.click()
  URL.revokeObjectURL(url)
  ElMessage.success('已导出，双击文件即可导入手机或电脑日历')
}

/** 本周待办条数（含已完成），用于空态判断 */
const weekTodoCount = computed(() => weekTodos.value.length)

async function load() {
  loading.value = true
  error.value = ''
  try {
    const res = await getWeekEvents(toISODate(monday.value))
    // 后端以周一为起点，回填一次保证与展示对齐
    events.value = res.events
    noticeCount.value = res.notice_count
    disclaimer.value = res.disclaimer
  } catch {
    error.value = '这一周的日历没能加载出来，可能是网络或服务暂时不可用。'
    events.value = []
  } finally {
    loading.value = false
  }
}

function goWeek(offset: number) {
  monday.value = shiftWeek(monday.value, offset)
  load()
}

function goToday() {
  monday.value = startOfWeek()
  load()
}

function openNotice(id: number) {
  router.push(`/notice/${id}`)
}

/** 侧栏：下周一以后的截止，按最近优先 */
async function loadUpcoming() {
  try {
    const res = await getNotices({
      deadline_status: 'upcoming',
      sort: 'deadline',
      page_size: 6,
      source_ids: subscribedSourceFilter(),
    })
    upcoming.value = res.items
  } catch {
    upcoming.value = []
  }
}

onMounted(() => {
  load()
  loadUpcoming()
})
</script>

<template>
  <div class="week-page">
    <section class="week-hero">
      <div class="zg-container">
        <h1>{{ mode === 'week' ? '我的本周日历' : '我的月历' }}</h1>
        <p class="week-sub">
          {{ mode === 'week'
            ? '把截止、考试与活动铺到一周上，一眼看清哪天撞车'
            : '整月铺开，哪天空、哪天挤，一眼看得出来' }}
        </p>
        <p class="week-headline">
          <AppIcon name="sparkle" :size="13" />
          {{ headline }}
        </p>
      </div>
    </section>

    <div class="zg-container week-body">
      <div class="week-toolbar">
        <div class="week-nav">
          <el-button text @click="mode === 'week' ? goWeek(-1) : goMonth(-1)">
            <AppIcon name="chevron-left" :size="15" />{{ mode === 'week' ? '上一周' : '上一月' }}
          </el-button>
          <el-button
            :disabled="mode === 'week' ? isCurrentWeek : isCurrentMonth"
            @click="mode === 'week' ? goToday() : goThisMonth()"
          >
            <AppIcon name="calendar" :size="14" />{{ mode === 'week' ? '回到本周' : '回到本月' }}
          </el-button>
          <el-button text @click="mode === 'week' ? goWeek(1) : goMonth(1)">
            {{ mode === 'week' ? '下一周' : '下一月' }}<AppIcon name="chevron-right" :size="15" />
          </el-button>
        </div>
        <div class="week-tools">
          <el-button size="small" @click="openCreate(toISODate(new Date()))">
            <AppIcon name="plus" :size="14" />添加待办
          </el-button>
          <el-button size="small" @click="exportIcs">
            <AppIcon name="download" :size="14" />导出到系统日历
          </el-button>
          <el-button
            v-if="notifySupported && permission !== 'granted'"
            size="small"
            type="primary"
            plain
            @click="onToggleNotify"
          >
            <AppIcon name="bell" :size="14" />开启提醒
          </el-button>
          <span v-else-if="permission === 'granted'" class="notify-on">
            <AppIcon name="bell" :size="13" />提醒已开启
          </span>
        </div>
        <div class="week-range">
          <div class="mode-switch" role="tablist">
            <button type="button" :class="{ on: mode === 'week' }" @click="setMode('week')">周</button>
            <button type="button" :class="{ on: mode === 'month' }" @click="setMode('month')">月</button>
          </div>
          <span class="range-text">{{ mode === 'week' ? weekLabel : monthLabelText }}</span>
          <span v-if="mode === 'week' && isCurrentWeek" class="week-tag">本周</span>
          <span v-else-if="mode === 'month' && isCurrentMonth" class="week-tag">本月</span>
        </div>
      </div>

      <div v-if="!loading && !error && mode === 'week'" class="week-summary">
        <span><b>{{ deadlineCount }}</b> 个截止</span>
        <span class="dot">·</span>
        <span><b>{{ eventCount }}</b> 个考试 / 活动</span>
        <span class="dot">·</span>
        <span><b>{{ todoCount }}</b> 个待办<span v-if="doneCount">（已办 {{ doneCount }}）</span></span>
        <span class="dot">·</span>
        <span>涉及 <b>{{ noticeCount }}</b> 条通知</span>
        <span class="dot">·</span>
        <span>分布在 <b>{{ activeDays }}</b> 天</span>
        <template v-if="weekFestivals.length">
          <span class="dot">·</span>
          <span class="summary-fest">
            <AppIcon name="sparkle" :size="12" />本周有 {{ weekFestivals.join('、') }}
          </span>
        </template>
      </div>

      <el-skeleton v-if="loading" :rows="6" animated />

      <el-alert v-else-if="error" :title="error" type="error" :closable="false" show-icon>
        <template #default>
          <el-button size="small" @click="load">重试</el-button>
        </template>
      </el-alert>

      <template v-else>
        <!-- 月视图 -->
        <div v-if="mode === 'month'" class="month-view">
          <div class="month-summary">
            <span><b>{{ monthStats.deadline }}</b> 个截止</span>
            <span class="dot">·</span>
            <span><b>{{ monthStats.event }}</b> 个考试 / 活动</span>
            <span class="dot">·</span>
            <span><b>{{ monthStats.todo }}</b> 个待办</span>
            <span class="dot">·</span>
            <span>分布在 <b>{{ monthStats.days }}</b> 天</span>
            <span class="month-hint">点任意一天看当天清单</span>
            <span v-if="monthLoading" class="month-loading">正在读取本月…</span>
          </div>

          <div class="month-grid">
            <div v-for="w in WEEKDAY_LABELS" :key="w" class="month-wd">{{ w }}</div>
            <button
              v-for="day in monthCells"
              :key="day.date"
              type="button"
              class="month-cell"
              :class="{
                out: !day.inMonth,
                today: day.isToday,
                past: day.isPast && day.inMonth,
                sel: day.date === selectedDate,
              }"
              @click="pickDay(day)"
            >
              <span class="mc-head">
                <span class="mc-num">{{ day.dayNum }}</span>
                <span
                  v-if="day.info.marks.length"
                  class="mc-fest"
                  :title="day.info.marks.map((m) => m.name).join(' · ')"
                >{{ day.info.marks[0]?.name }}</span>
                <span v-else-if="day.info.lunar" class="mc-lunar">{{ day.info.lunar }}</span>
              </span>
              <span class="mc-list">
                <span
                  v-for="(e, i) in day.events.slice(0, 2)"
                  :key="`${day.date}-${e.kind}-${e.notice_id}-${e.todo_id ?? ''}-${i}`"
                  class="mc-ev"
                  :class="e.kind"
                >{{ e.title }}</span>
                <span v-if="day.events.length > 2" class="mc-more">
                  还有 {{ day.events.length - 2 }} 项
                </span>
              </span>
            </button>
          </div>

          <div v-if="selectedDay" class="month-day-panel">
            <div class="mdp-head">
              <h3>
                {{ formatDate(selectedDay.date) }}
                <span class="mdp-wd">{{ selectedDay.weekday }}</span>
              </h3>
              <el-button size="small" text @click="openCreate(selectedDay.date)">
                <AppIcon name="plus" :size="13" />加待办
              </el-button>
            </div>
            <p v-if="selectedDay.events.length === 0" class="mdp-empty">
              这一天没有写明日期的截止或活动
            </p>
            <div v-else class="mdp-list">
              <button
                v-for="e in selectedDay.events"
                :key="`${e.kind}-${e.notice_id}-${e.todo_id ?? ''}`"
                type="button"
                class="mdp-item"
                :class="e.kind"
                @click="onEventClick(e)"
              >
                <span class="mdp-label">{{ e.label }}</span>
                <span v-if="e.time" class="mdp-time">{{ e.time }}</span>
                <span class="mdp-title">{{ e.title }}</span>
                <span class="mdp-src">{{ e.kind === 'todo' ? '我的待办' : e.category }}</span>
              </button>
            </div>
          </div>
        </div>

        <template v-else>
        <el-alert
          v-if="calendarEvents.length === 0"
          class="week-empty-tip"
          type="info"
          :closable="false"
          show-icon
          title="这一周没有写明具体日期的截止或活动"
          description="原文没写日期的通知不会被推测着塞进日历，它们在「全部通知」里标为「待核实」。可以翻到下一周，或自己加一条待办。"
        />
        <div class="week-main">
          <div class="week-cal">
            <div class="week-grid">
          <div
            v-for="day in daysWithMarks"
            :key="day.date"
            class="week-col"
            :class="[
              { today: day.isToday, past: day.isPast },
              day.primary ? `day-${day.primary.kind}` : '',
            ]"
          >
            <header class="col-head">
              <div class="col-head-top">
                <span class="col-weekday">{{ day.weekday }}</span>
                <span class="col-day">{{ day.dayNum }}</span>
                <span v-if="day.isToday" class="col-today-tag">今天</span>
              </div>
              <div class="col-head-sub" :title="day.marks.map((m) => m.name).join(' · ')">
                <span v-if="day.primary" class="mark" :class="`mark-${day.primary.kind}`">
                  <AppIcon :name="day.primary.kind === 'term' ? 'sun' : 'sparkle'" :size="11" />
                  {{ day.primary.name }}
                </span>
                <span v-else class="col-lunar">农历{{ day.lunar }}</span>
              </div>
            </header>

            <div v-if="day.events.length === 0" class="col-empty">—</div>

            <template v-for="e in day.events" :key="e.todo_id ?? `${e.notice_id}-${e.date}-${e.kind}`">
              <!-- 待办：勾选框单独响应，点其它位置进编辑 -->
              <div
                v-if="e.kind === 'todo'"
                class="event-card todo"
                :class="{ past: day.isPast, done: e.done }"
                role="button"
                tabindex="0"
                @click="onEventClick(e)"
                @keydown.enter="onEventClick(e)"
              >
                <div class="event-top">
                  <el-checkbox
                    :model-value="e.done"
                    size="small"
                    class="event-check"
                    @click.stop
                    @change="onToggleDone(e)"
                  />
                  <span class="event-label">{{ e.label }}</span>
                  <span v-if="e.time" class="event-time">{{ e.time }}</span>
                </div>
                <div class="event-title">{{ e.title }}</div>
                <div class="event-cat">我的待办</div>
              </div>

              <button
                v-else
                type="button"
                class="event-card"
                :class="[e.kind, { past: day.isPast }]"
                @click="onEventClick(e)"
              >
                <div class="event-top">
                  <span class="event-label">{{ e.label }}</span>
                  <span v-if="e.time" class="event-time">{{ e.time }}</span>
                </div>
                <div class="event-title">{{ e.title }}</div>
                <div class="event-cat">{{ e.category }}</div>
              </button>
            </template>

            <button type="button" class="col-add" @click="openCreate(day.date)">+ 待办</button>
          </div>
        </div>

            <div class="week-legend">
              <span class="legend-item"><i class="swatch deadline" /> 报名/参与截止</span>
              <span class="legend-item"><i class="swatch event" /> 考试、活动等发生时间</span>
              <span class="legend-item"><i class="swatch todo" /> 我的待办（自己加的）</span>
              <span class="legend-note">{{ disclaimer }}</span>
            </div>
          </div>

          <aside class="week-side">
            <div class="side-head">
              <h3><AppIcon name="calendar" :size="15" />下周以后</h3>
              <p>本周没排上的，提前看一眼</p>
            </div>
            <div v-if="upcoming.length === 0" class="side-empty">暂时没有更远的截止日期</div>
            <button
              v-for="n in upcoming"
              :key="n.id"
              type="button"
              class="side-item"
              @click="openNotice(n.id)"
            >
              <div class="side-date">
                {{ formatDate(n.deadline_date) }}
                <span class="side-badge">{{ deadlineLabel(n.deadline_date, true) }}</span>
              </div>
              <div class="side-title">{{ n.title }}</div>
            </button>
            <router-link to="/notices" class="side-more">查看全部通知 →</router-link>
          </aside>
        </div>

        <div class="week-foot">
          <router-link to="/notices">
            <el-button>去「全部通知」按截止时间翻看</el-button>
          </router-link>
        </div>
        </template>
      </template>

      <TodoDialog
        v-model="dialogVisible"
        :todo="editingTodo"
        :default-date="dialogDate"
        @save="onSaveTodo"
        @remove="onRemoveTodo"
      />
    </div>
  </div>
</template>

<style scoped>
.week-page {
  padding-bottom: 48px;
}
.week-hero {
  padding: 34px 0 26px;
  background: linear-gradient(160deg, rgba(46, 125, 96, 0.1), rgba(46, 125, 96, 0.02));
  border-bottom: 1px solid var(--zg-border, #e8ecef);
}
.week-hero h1 {
  margin: 0 0 8px;
  font-size: 28px;
  letter-spacing: -0.5px;
}
.week-sub {
  margin: 0;
  color: var(--zg-text-secondary);
}
.week-headline {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  margin: 12px 0 0;
  padding: 4px 12px 4px 10px;
  font-size: 12.5px;
  font-weight: 600;
  color: #2e7d60;
  background: rgba(46, 125, 96, 0.09);
  border: 1px solid rgba(46, 125, 96, 0.16);
  border-radius: 999px;
}
.week-body {
  padding-top: 22px;
}
.week-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
  flex-wrap: wrap;
  margin-bottom: 12px;
}
.week-nav {
  display: flex;
  align-items: center;
  gap: 4px;
}
.week-nav :deep(.el-button),
.week-tools :deep(.el-button) {
  gap: 5px;
}
.week-range {
  font-size: 16px;
  font-weight: 600;
  display: flex;
  align-items: center;
  gap: 8px;
}
.week-tag {
  padding: 1px 8px;
  font-size: 12px;
  font-weight: 600;
  border-radius: 999px;
  color: #2e7d60;
  background: rgba(46, 125, 96, 0.12);
}
.week-summary {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  font-size: 13px;
  color: var(--zg-text-secondary);
  margin-bottom: 16px;
}
.week-summary b {
  color: var(--zg-text);
  font-size: 15px;
}
.dot {
  opacity: 0.45;
}
.summary-fest {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 1px 9px;
  font-weight: 600;
  color: #b03a3a;
  background: rgba(214, 74, 74, 0.1);
  border-radius: 999px;
}
.week-empty-tip {
  margin-bottom: 14px;
}
/* 侧栏不再与 7 列并排：容器宽度一旦不够，第 7 列就会被横向滚动吃掉。
   星期一到星期日优先，侧栏一律排到下面。 */
.week-main {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: 18px;
  align-items: start;
}
.week-cal {
  min-width: 0;
  overflow-x: auto;
  padding-bottom: 4px;
}
.week-side {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(240px, 1fr));
  column-gap: 18px;
  padding: 14px 16px 12px;
  border: 1px solid var(--zg-border, #e8ecef);
  border-radius: 12px;
  background: var(--zg-card, #fff);
}
.week-side .side-head,
.week-side .side-more {
  grid-column: 1 / -1;
}
.side-head h3 {
  margin: 0 0 3px;
  font-size: 15px;
}
.side-head p {
  margin: 0 0 10px;
  font-size: 12px;
  color: var(--zg-text-secondary);
}
.side-empty {
  padding: 10px 0;
  font-size: 12.5px;
  color: var(--zg-text-secondary);
}
.side-item {
  display: block;
  width: 100%;
  padding: 9px 0;
  text-align: left;
  border: none;
  border-top: 1px dashed var(--zg-border, #e8ecef);
  background: transparent;
  cursor: pointer;
  font: inherit;
}
.side-item:hover .side-title {
  color: #2e7d60;
}
.side-date {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  font-weight: 600;
  color: var(--zg-text);
  margin-bottom: 3px;
}
.side-badge {
  font-weight: 400;
  color: var(--zg-text-secondary);
}
.side-title {
  font-size: 12.5px;
  line-height: 1.5;
  color: var(--zg-text);
  display: -webkit-box;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
  overflow: hidden;
}
.side-more {
  display: block;
  margin-top: 10px;
  font-size: 12.5px;
  color: #2e7d60;
  text-decoration: none;
}
.week-grid {
  display: grid;
  grid-template-columns: repeat(7, minmax(120px, 1fr));
  gap: 10px;
  min-width: 860px;
}
.week-col {
  position: relative;
  min-height: 230px;
  padding: 10px 9px 12px;
  border: 1px solid var(--zg-border, #e8ecef);
  border-top-width: 3px;
  border-top-color: transparent;
  border-radius: 12px;
  background-color: var(--zg-card, #fff);
  display: flex;
  flex-direction: column;
  gap: 8px;
  transition: border-color 0.15s ease, box-shadow 0.15s ease;
}
/* 列顶色条：有节日/节气的那天一眼可见 */
.week-col.day-holiday {
  border-top-color: #d64a4a;
  background-image: linear-gradient(180deg, rgba(214, 74, 74, 0.06), transparent 78px);
}
.week-col.day-festival {
  border-top-color: #d98324;
  background-image: linear-gradient(180deg, rgba(217, 131, 36, 0.06), transparent 78px);
}
.week-col.day-term {
  border-top-color: #3d8f9e;
  background-image: linear-gradient(180deg, rgba(61, 143, 158, 0.055), transparent 78px);
}
.week-col.today {
  box-shadow: 0 0 0 2px rgba(46, 125, 96, 0.4), 0 8px 20px rgba(46, 125, 96, 0.09);
}
.week-col.past {
  background-color: rgba(0, 0, 0, 0.015);
}
.col-head {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding-bottom: 7px;
  border-bottom: 1px dashed var(--zg-border, #e8ecef);
}
.col-head-top {
  display: flex;
  align-items: center;
  gap: 6px;
}
.col-head-sub {
  display: flex;
  align-items: center;
  gap: 4px;
  min-height: 18px;
  overflow: hidden;
}
.col-weekday {
  font-size: 12.5px;
  color: var(--zg-text-secondary);
}
.col-day {
  font-size: 18px;
  font-weight: 700;
  line-height: 1;
}
.week-col.today .col-day {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 26px;
  height: 26px;
  padding: 0 5px;
  font-size: 16px;
  color: #fff;
  border-radius: 999px;
  background: linear-gradient(135deg, #3fa982, #2e7d60);
  box-shadow: 0 2px 7px rgba(46, 125, 96, 0.3);
}
.mark {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  max-width: 100%;
  padding: 1px 7px;
  font-size: 10.5px;
  font-weight: 700;
  line-height: 1.6;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  border-radius: 999px;
}
.mark-holiday {
  color: #b03a3a;
  background: rgba(214, 74, 74, 0.13);
}
.mark-festival {
  color: #a9681a;
  background: rgba(217, 131, 36, 0.15);
}
.mark-term {
  color: #2f7f8c;
  background: rgba(61, 143, 158, 0.14);
}
.col-lunar {
  font-size: 11px;
  color: var(--zg-text-secondary);
  opacity: 0.9;
}
.col-today-tag {
  margin-left: auto;
  padding: 0 7px;
  font-size: 11px;
  font-weight: 600;
  line-height: 1.7;
  color: #2e7d60;
  background: rgba(46, 125, 96, 0.1);
  border-radius: 999px;
}
.col-empty {
  flex: 1;
  display: flex;
  align-items: center;
  justify-content: center;
  color: var(--zg-text-secondary);
  opacity: 0.35;
}
.event-card {
  display: block;
  width: 100%;
  text-align: left;
  padding: 8px 9px;
  border-radius: 9px;
  border: 1px solid transparent;
  background: rgba(46, 125, 96, 0.07);
  cursor: pointer;
  font: inherit;
  transition: transform 0.12s ease, box-shadow 0.12s ease;
}
.event-card:hover {
  transform: translateY(-1px);
  box-shadow: 0 4px 12px rgba(0, 0, 0, 0.08);
}
.event-card.event {
  background: rgba(230, 145, 56, 0.1);
}
.event-card.todo {
  background: #fff;
  border-color: rgba(46, 125, 96, 0.28);
  border-left: 3px solid #2e7d60;
}
.event-card.todo.done {
  background: rgba(46, 125, 96, 0.04);
  border-left-color: rgba(46, 125, 96, 0.35);
}
.event-card.todo.done .event-title {
  /* -webkit-box 下行内删除线不渲染，完成态改成普通块级再划线 */
  display: block;
  -webkit-line-clamp: unset;
  overflow: visible;
  text-decoration: line-through;
  color: var(--zg-text-secondary);
}
.event-card.todo.done .event-label {
  color: var(--zg-text-secondary);
}
.event-check {
  margin-right: 2px;
  height: 16px;
}
.col-add {
  width: 100%;
  margin-top: 4px;
  padding: 4px 0;
  border: 1px dashed rgba(46, 125, 96, 0.3);
  border-radius: 7px;
  background: none;
  font: inherit;
  font-size: 11.5px;
  color: #2e7d60;
  cursor: pointer;
  opacity: 0;
  transition: opacity 0.12s ease;
}
.week-col:hover .col-add,
.week-col.today .col-add,
.col-add:focus-visible {
  opacity: 1;
}
.col-add:hover {
  background: rgba(46, 125, 96, 0.07);
}
@media (hover: none) {
  .col-add {
    opacity: 1;
  }
}
.event-card.past {
  opacity: 0.55;
}
.event-top {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-bottom: 4px;
}
.event-label {
  font-size: 11px;
  font-weight: 700;
  color: #2e7d60;
}
.event-card.event .event-label {
  color: #b4671c;
}
.event-time {
  font-size: 11px;
  color: var(--zg-text-secondary);
}
.event-title {
  font-size: 12.5px;
  line-height: 1.45;
  color: var(--zg-text);
  display: -webkit-box;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 3;
  overflow: hidden;
}
.event-cat {
  margin-top: 5px;
  font-size: 11px;
  color: var(--zg-text-secondary);
}
.week-legend {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 16px;
  margin-top: 18px;
  font-size: 12.5px;
  color: var(--zg-text-secondary);
}
.legend-item {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.swatch {
  width: 10px;
  height: 10px;
  border-radius: 3px;
  display: inline-block;
}
.swatch.deadline {
  background: rgba(46, 125, 96, 0.55);
}
.swatch.event {
  background: rgba(230, 145, 56, 0.65);
}
.swatch.todo {
  background: #fff;
  border: 1.5px solid #2e7d60;
}
.week-tools {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.notify-on {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-size: 12px;
  color: #2e7d60;
}
.legend-note {
  flex: 1 1 320px;
  min-width: 240px;
}
.week-foot {
  margin-top: 26px;
}

/* 窄屏时 7 列换成 2 列 / 1 列，星期顺序不变 */
@media (max-width: 900px) {
  .week-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
    min-width: 0;
  }
  .week-col {
    min-height: 150px;
  }
}
@media (max-width: 560px) {
  .week-grid {
    grid-template-columns: 1fr;
    min-width: 0;
  }
  .week-col {
    min-height: 0;
  }
  .col-empty {
    display: none;
  }
  .week-hero h1 {
    font-size: 23px;
  }
}

/* ---------------- 月视图 ---------------- */
.mode-switch {
  display: inline-flex;
  padding: 2px;
  margin-right: 10px;
  background: rgba(46, 125, 96, 0.08);
  border-radius: 999px;
  vertical-align: middle;
}
.mode-switch button {
  border: none;
  background: none;
  padding: 3px 12px;
  font-size: 12.5px;
  color: var(--zg-text-secondary);
  border-radius: 999px;
  cursor: pointer;
  transition: all 0.15s ease;
}
.mode-switch button.on {
  background: #fff;
  color: #2e7d60;
  font-weight: 600;
  box-shadow: 0 1px 3px rgba(0, 0, 0, 0.08);
}
.month-view {
  padding-top: 4px;
}
.month-summary {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  margin-bottom: 12px;
  font-size: 13px;
  color: var(--zg-text-secondary);
}
.month-summary b {
  color: var(--zg-text, #1f2329);
}
.month-loading {
  margin-left: 8px;
  color: #2e7d60;
}
.month-hint {
  margin-left: auto;
  font-size: 12px;
  color: #9aa3ad;
}
.month-grid {
  display: grid;
  grid-template-columns: repeat(7, minmax(0, 1fr));
  gap: 6px;
}
.month-wd {
  padding: 4px 0;
  text-align: center;
  font-size: 12px;
  color: var(--zg-text-secondary);
}
.month-cell {
  display: flex;
  flex-direction: column;
  gap: 3px;
  min-height: 96px;
  padding: 6px 7px;
  text-align: left;
  background: #fff;
  border: 1px solid var(--zg-border, #e8ecef);
  border-radius: 10px;
  cursor: pointer;
  transition: border-color 0.15s ease, box-shadow 0.15s ease, background 0.15s ease;
}
.month-cell:hover {
  border-color: rgba(46, 125, 96, 0.45);
}
.month-cell.out {
  background: #fafbfc;
}
.month-cell.out .mc-num {
  color: #c2c8cf;
}
.month-cell.past .mc-num {
  color: #9aa3ad;
}
.month-cell.today {
  border-color: #2e7d60;
  box-shadow: inset 0 0 0 1px rgba(46, 125, 96, 0.35);
}
.month-cell.sel {
  background: rgba(46, 125, 96, 0.06);
  border-color: #2e7d60;
}
.mc-head {
  display: flex;
  align-items: baseline;
  gap: 5px;
  min-width: 0;
}
.mc-num {
  font-size: 13px;
  font-weight: 600;
}
.month-cell.today .mc-num {
  color: #2e7d60;
}
.mc-fest {
  font-size: 10.5px;
  color: #c0392b;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.mc-lunar {
  font-size: 10.5px;
  color: #a0a7b0;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.mc-list {
  display: flex;
  flex-direction: column;
  gap: 2px;
  overflow: hidden;
}
.mc-ev {
  max-width: 100%;
  padding: 1px 4px;
  font-size: 11px;
  line-height: 1.35;
  border-radius: 4px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.mc-ev.deadline {
  background: #fdeeee;
  color: #b45b5b;
}
.mc-ev.event {
  background: #eaf1ef;
  color: #2f6f5e;
}
.mc-ev.todo {
  background: #f2f0fb;
  color: #5b5b9a;
}
.mc-more {
  font-size: 10.5px;
  color: #9aa3ad;
}
.month-day-panel {
  margin-top: 14px;
  padding: 14px;
  background: #fff;
  border: 1px solid var(--zg-border, #e8ecef);
  border-radius: 12px;
}
.mdp-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.mdp-head h3 {
  margin: 0;
  font-size: 15px;
}
.mdp-wd {
  margin-left: 6px;
  font-size: 12px;
  font-weight: 400;
  color: var(--zg-text-secondary);
}
.mdp-empty {
  margin: 8px 0 0;
  font-size: 13px;
  color: var(--zg-text-secondary);
}
.mdp-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin-top: 10px;
}
.mdp-item {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  padding: 8px 10px;
  font-size: 13px;
  text-align: left;
  background: #fbfcfc;
  border: 1px solid var(--zg-border, #e8ecef);
  border-radius: 8px;
  cursor: pointer;
}
.mdp-item:hover {
  border-color: rgba(46, 125, 96, 0.4);
}
.mdp-label {
  flex-shrink: 0;
  padding: 1px 6px;
  font-size: 11px;
  border-radius: 4px;
}
.mdp-item.deadline .mdp-label {
  background: #fdeeee;
  color: #b45b5b;
}
.mdp-item.event .mdp-label {
  background: #eaf1ef;
  color: #2f6f5e;
}
.mdp-item.todo .mdp-label {
  background: #f2f0fb;
  color: #5b5b9a;
}
.mdp-time {
  flex-shrink: 0;
  font-size: 12px;
  color: #2e7d60;
}
.mdp-title {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
.mdp-src {
  flex-shrink: 0;
  font-size: 11.5px;
  color: var(--zg-text-secondary);
}

@media (max-width: 760px) {
  .month-grid {
    gap: 4px;
  }
  .month-cell {
    min-height: 58px;
    padding: 4px;
    border-radius: 8px;
  }
  .mc-fest,
  .mc-lunar {
    display: none;
  }
  .mc-list {
    flex-direction: row;
    gap: 3px;
    margin-top: 2px;
  }
  .mc-ev {
    width: 6px;
    height: 6px;
    padding: 0;
    font-size: 0;
    border-radius: 50%;
  }
  .mc-more {
    display: none;
  }
  .mdp-title {
    white-space: normal;
  }
}
</style>
