import { describe, expect, it } from 'vitest'
import { checkWechatAccount, suggestWechatAccounts } from '@/api/sources'

describe('公众号推荐与存在性校验', () => {
  it('输入关键词时能筛出已核实的公众号', async () => {
    const all = await suggestWechatAccounts()
    expect(all.length).toBeGreaterThan(0)
    expect(all.every((item) => item.verified)).toBe(true)

    const matched = await suggestWechatAccounts('财务')
    expect(matched.map((item) => item.name)).toContain('成都大学财务处')

    const names = all.map((item) => item.name)
    expect(names).toContain('学信网')
    expect(names).toContain('四川省教育考试院')
    expect(names).toContain('电子商务三创赛')

    const byCategory = await suggestWechatAccounts('竞赛')
    expect(byCategory.map((item) => item.name)).toContain('电子商务三创赛')
  })

  it('推荐中的公众号校验通过，未收录的名称不通过', async () => {
    const known = await checkWechatAccount('成都大学')
    expect(known.exists).toBe(true)
    expect(known.matched).toBe('成都大学')

    const unknown = await checkWechatAccount('随便编的公众号')
    expect(unknown.exists).toBe(false)
    expect(unknown.reason).toBeTruthy()
  })
})
