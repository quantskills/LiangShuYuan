export interface PandaAIExperienceConfig {
  brandName: string
  markText: string
  primaryLight: string
  primaryDark: string
  welcome: string
  heroHeadline: string
  quickTasks: string[]
}

export const DEFAULT_EXPERIENCE_CONFIG: PandaAIExperienceConfig = Object.freeze({
  brandName: 'PandaAI',
  markText: '',
  primaryLight: '#087f5b',
  primaryDark: '#63e6be',
  welcome: '用 PandaData 开始一项可追溯的金融研究',
  heroHeadline: '让世界看见你的alpha',
  quickTasks: [
    '查找可以获取 A 股日线行情的 PandaData 方法，并先阅读方法文档。',
    '查询指定公司的财务指标，注明来源、参数与数据截止日期。',
    '把本次 PandaData 查询结果保存到 PandaAI Research，并生成对比图。',
  ],
})

function text(value: unknown, fallback: string, max: number): string {
  return typeof value === 'string' && value.trim() !== '' ? value.trim().slice(0, max) : fallback
}

function color(value: unknown, fallback: string): string {
  return typeof value === 'string' && /^(?:#[\da-f]{3,8}|(?:rgb|hsl)a?\([^;{}]+\))$/iu.test(value.trim())
    ? value.trim()
    : fallback
}

/** Read a public presentation-only override; secrets are intentionally unsupported. */
export function resolveExperienceConfig(value: unknown): PandaAIExperienceConfig {
  const input = typeof value === 'object' && value !== null && !Array.isArray(value) ? value as Record<string, unknown> : {}
  const tasks = Array.isArray(input.quickTasks)
    ? input.quickTasks.filter(item => typeof item === 'string' && item.trim() !== '').map(item => (item as string).trim().slice(0, 240)).slice(0, 8)
    : DEFAULT_EXPERIENCE_CONFIG.quickTasks
  return {
    brandName: text(input.brandName, DEFAULT_EXPERIENCE_CONFIG.brandName, 40),
    markText: text(input.markText, DEFAULT_EXPERIENCE_CONFIG.markText, 3),
    primaryLight: color(input.primaryLight, DEFAULT_EXPERIENCE_CONFIG.primaryLight),
    primaryDark: color(input.primaryDark, DEFAULT_EXPERIENCE_CONFIG.primaryDark),
    welcome: text(input.welcome, DEFAULT_EXPERIENCE_CONFIG.welcome, 160),
    heroHeadline: text(input.heroHeadline, DEFAULT_EXPERIENCE_CONFIG.heroHeadline, 80),
    quickTasks: tasks.length > 0 ? tasks : DEFAULT_EXPERIENCE_CONFIG.quickTasks,
  }
}

declare global {
  interface Window { __PANDAAI_EXPERIENCE_CONFIG__?: Partial<PandaAIExperienceConfig> }
}
