<script setup lang="ts">
/**
 * 统一线条图标。手写这几个 path 而不是引入图标库：
 * 全站只用七八个图标，多一个依赖不如多两行 path 划算，而且颜色跟着 currentColor 走。
 */
import { computed } from 'vue'

export type IconName =
  | 'chevron-left'
  | 'chevron-right'
  | 'plus'
  | 'download'
  | 'bell'
  | 'sparkle'
  | 'sun'
  | 'calendar'

const PATHS: Record<IconName, string[]> = {
  'chevron-left': ['M15 18l-6-6 6-6'],
  'chevron-right': ['M9 6l6 6-6 6'],
  plus: ['M12 5v14', 'M5 12h14'],
  download: ['M12 3v11', 'M8 10l4 4 4-4', 'M4 19h16'],
  bell: [
    'M18 8a6 6 0 1 0-12 0c0 6-2 8-2 8h16s-2-2-2-8',
    'M10.4 20a2 2 0 0 0 3.2 0',
  ],
  sparkle: ['M12 3.5l1.7 4.6 4.6 1.7-4.6 1.7L12 16.1l-1.7-4.6L5.7 9.8l4.6-1.7L12 3.5z'],
  sun: [
    'M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8z',
    'M12 2.5v2',
    'M12 19.5v2',
    'M2.5 12h2',
    'M19.5 12h2',
    'M5.2 5.2l1.4 1.4',
    'M17.4 17.4l1.4 1.4',
    'M5.2 18.8l1.4-1.4',
    'M17.4 6.6l1.4-1.4',
  ],
  calendar: [
    'M8 2.5v3',
    'M16 2.5v3',
    'M3.5 9.5h17',
    'M5.5 4.5h13a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2h-13a2 2 0 0 1-2-2v-12a2 2 0 0 1 2-2z',
  ],
}

const props = withDefaults(defineProps<{ name: IconName; size?: number; stroke?: number }>(), {
  size: 16,
  stroke: 1.8,
})

const paths = computed(() => PATHS[props.name] ?? [])
</script>

<template>
  <svg
    class="app-icon"
    :width="size"
    :height="size"
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    :stroke-width="stroke"
    stroke-linecap="round"
    stroke-linejoin="round"
    aria-hidden="true"
    focusable="false"
  >
    <path v-for="(d, index) in paths" :key="index" :d="d" />
  </svg>
</template>

<style scoped>
.app-icon {
  display: inline-block;
  vertical-align: -0.15em;
  flex: none;
}
</style>
