import { CATEGORY_KEYS } from '@/config/categories'

const STORAGE_KEY = 'zg_focused_categories'
const VERSION_KEY = 'zg_focused_categories_version'

/**
 * 类别集合版本：每新增一类就 +1，并把新类别登记到 ADDED_IN_VERSION。
 * 用户存过订阅后，老类别不再自动进入首页，但「这一次新增的类别」要自动补上，
 * 否则新上的类别会因为用户从没勾过而永远看不到。
 */
const CURRENT_VERSION = 'v2'
const ADDED_IN_VERSION: Record<string, string[]> = {
  v2: ['人物风采'],
}

function migrateNewCategories(prefs: string[]): string[] {
  let version = ''
  try {
    version = localStorage.getItem(VERSION_KEY) ?? ''
  } catch {
    return prefs
  }
  if (version === CURRENT_VERSION) return prefs
  const merged = [...prefs]
  for (const [ver, keys] of Object.entries(ADDED_IN_VERSION)) {
    if (version && ver <= version) continue
    for (const key of keys) if (!merged.includes(key)) merged.push(key)
  }
  try {
    localStorage.setItem(VERSION_KEY, CURRENT_VERSION)
  } catch {
    /* 存不进去就下次再来一次，不影响本次结果 */
  }
  return merged
}

/** 用户是否保存过订阅设置；没有保存过时首页会给出一份精简的默认订阅 */
export function hasFocusPreferences(): boolean {
  try {
    return localStorage.getItem(STORAGE_KEY) !== null
  } catch {
    return false
  }
}

/**
 * 用户订阅的类别。
 * 类别会随新网站接入而扩充，因此这里接受任意字符串键；传入 availableKeys 时只返回当前真实存在的类别。
 * 未设置过时默认全部关注（兼容旧行为，首页会另行给出精简默认值）。
 */
export function getFocusedCategories(availableKeys?: string[]): string[] {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    if (raw === null) return availableKeys ? [...new Set(availableKeys)] : [...CATEGORY_KEYS]
    const parsed: unknown = JSON.parse(raw)
    if (!Array.isArray(parsed)) return availableKeys ? [...new Set(availableKeys)] : [...CATEGORY_KEYS]
    const available = availableKeys ? new Set(availableKeys) : null
    const result: string[] = []
    for (const key of parsed) {
      if (typeof key !== 'string' || !key.trim()) continue
      if (available && !available.has(key)) continue
      if (!result.includes(key)) result.push(key)
    }
    const merged = migrateNewCategories(result)
    if (merged !== result) localStorage.setItem(STORAGE_KEY, JSON.stringify(merged))
    return merged
  } catch {
    return availableKeys ? [...new Set(availableKeys)] : [...CATEGORY_KEYS]
  }
}

/** 保存订阅类别（保留新网站带来的任意类别，自动去重） */
export function setFocusedCategories(keys: string[]): void {
  const valid: string[] = []
  for (const key of keys) {
    if (typeof key !== 'string' || !key.trim()) continue
    if (!valid.includes(key)) valid.push(key)
  }
  localStorage.setItem(STORAGE_KEY, JSON.stringify(valid))
  // 用户手动存过一次，就算「这一版的类别他都见过了」，之后不再自动补任何一类
  localStorage.setItem(VERSION_KEY, CURRENT_VERSION)
}

/** 切换单个类别，返回切换后是否订阅 */
export function toggleFocusedCategory(key: string): boolean {
  const next = new Set(getFocusedCategories())
  if (next.has(key)) next.delete(key)
  else next.add(key)
  setFocusedCategories([...next])
  return next.has(key)
}

/** 某个类别是否在用户的订阅范围内 */
export function isCategoryFocused(key: string): boolean {
  return getFocusedCategories().includes(key)
}
