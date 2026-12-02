<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { REMIND_LABELS } from '@/types/todo'
import type { RemindKind, Todo } from '@/types/todo'
import { localStamp, atLocal } from '@/utils/todos'

const props = defineProps<{
  modelValue: boolean
  todo: Todo | null
  defaultDate: string
}>()

const emit = defineEmits<{
  'update:modelValue': [value: boolean]
  save: [payload: {
    title: string
    date: string
    time: string | null
    note: string
    remind: RemindKind
    remindAt: string | null
    noticeId?: number
  }]
  remove: [id: string]
}>()

const visible = computed({
  get: () => props.modelValue,
  set: (v: boolean) => emit('update:modelValue', v),
})

const form = reactive({
  title: '',
  date: '',
  time: '',
  note: '',
  remind: 'same-day' as RemindKind,
  custom: '',
})

const editing = computed(() => props.todo !== null)

function reset() {
  const t = props.todo
  form.title = t?.title ?? ''
  form.date = t?.date ?? props.defaultDate
  form.time = t?.time ?? ''
  form.note = t?.note ?? ''
  form.remind = t?.remind ?? 'same-day'
  form.custom = t?.remind === 'custom' && t.remindAt ? t.remindAt : ''
}

watch(
  () => [props.modelValue, props.todo?.id],
  () => {
    if (props.modelValue) reset()
  },
  { immediate: true },
)

const preview = computed(() => {
  if (form.remind === 'none') return '不会提醒'
  if (form.remind === 'custom') return form.custom ? `将在 ${form.custom.replace('T', ' ')} 提醒` : '请选择提醒时间'
  const base = atLocal(form.date, form.time || '09:00')
  if (!base) return ''
  const at =
    form.remind === 'same-day'
      ? new Date(base.getFullYear(), base.getMonth(), base.getDate(), 9, 0)
      : new Date(base.getTime() - (form.remind === '1h' ? 3600_000 : 86_400_000))
  return `将在 ${localStamp(at).replace('T', ' ')} 提醒`
})

function submit() {
  const title = form.title.trim()
  if (!title) {
    ElMessage.warning('先给待办起个名字')
    return
  }
  if (!form.date) {
    ElMessage.warning('请选择日期')
    return
  }
  if (form.remind === 'custom' && !form.custom) {
    ElMessage.warning('自定义提醒需要选择时间')
    return
  }
  emit('save', {
    title,
    date: form.date,
    time: form.time || null,
    note: form.note,
    remind: form.remind,
    remindAt: form.remind === 'custom' ? form.custom : null,
    noticeId: props.todo?.noticeId,
  })
  visible.value = false
}

function onRemove() {
  if (props.todo) emit('remove', props.todo.id)
  visible.value = false
}

const remindOptions = (Object.keys(REMIND_LABELS) as RemindKind[]).map((key) => ({
  value: key,
  label: REMIND_LABELS[key],
}))
</script>

<template>
  <el-dialog
    v-model="visible"
    :title="editing ? '编辑待办' : '添加待办'"
    width="440px"
    align-center
    class="todo-dialog"
  >
    <el-form label-position="top">
      <el-form-item label="要做什么">
        <el-input v-model="form.title" maxlength="60" show-word-limit placeholder="例如：提交华灿奖作品" />
      </el-form-item>

      <div class="row">
        <el-form-item label="日期">
          <el-date-picker
            v-model="form.date"
            type="date"
            value-format="YYYY-MM-DD"
            placeholder="选择日期"
            style="width: 100%"
          />
        </el-form-item>
        <el-form-item label="时间（可空）">
          <el-time-picker
            v-model="form.time"
            format="HH:mm"
            value-format="HH:mm"
            placeholder="整日"
            style="width: 100%"
          />
        </el-form-item>
      </div>

      <el-form-item label="提醒">
        <el-select v-model="form.remind" style="width: 100%">
          <el-option v-for="o in remindOptions" :key="o.value" :label="o.label" :value="o.value" />
        </el-select>
      </el-form-item>

      <el-form-item v-if="form.remind === 'custom'" label="提醒时间">
        <el-date-picker
          v-model="form.custom"
          type="datetime"
          value-format="YYYY-MM-DDTHH:mm"
          format="YYYY-MM-DD HH:mm"
          placeholder="选择提醒时刻"
          style="width: 100%"
        />
      </el-form-item>

      <el-form-item label="备注（可空）">
        <el-input v-model="form.note" type="textarea" :rows="2" maxlength="200" placeholder="地点、材料、要找的人…" />
      </el-form-item>

      <p class="preview">{{ preview }}</p>
      <p class="hint">
        浏览器通知只在页面打开时有效；想关掉网页也被提醒，用日历里的「导出到系统日历」。
      </p>
    </el-form>

    <template #footer>
      <div class="dialog-foot">
        <el-button v-if="editing" type="danger" text @click="onRemove">删除</el-button>
        <span class="spacer" />
        <el-button @click="visible = false">取消</el-button>
        <el-button type="primary" @click="submit">{{ editing ? '保存' : '添加' }}</el-button>
      </div>
    </template>
  </el-dialog>
</template>

<style scoped>
.row {
  display: grid;
  grid-template-columns: 1.2fr 1fr;
  gap: 12px;
}
.preview {
  margin: 0 0 6px;
  font-size: 12.5px;
  color: #2e7d60;
}
.hint {
  margin: 0;
  font-size: 12px;
  line-height: 1.5;
  color: var(--zg-text-secondary, #7a8794);
}
.dialog-foot {
  display: flex;
  align-items: center;
  gap: 8px;
}
.spacer {
  flex: 1;
}
@media (max-width: 480px) {
  .row {
    grid-template-columns: 1fr;
  }
}
</style>
