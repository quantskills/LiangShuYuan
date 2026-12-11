import { describe, expect, it } from 'vitest'
import { DEFAULT_EXPERIENCE_CONFIG, resolveExperienceConfig } from '../src/client/config.js'
import { PandaAIBrandMark, PandaAIBrandName } from '../src/client/Brand.js'

describe('PandaAI Experience configuration', () => {
  it('uses branded defaults and accepts bounded presentation overrides', () => {
    expect(resolveExperienceConfig(undefined)).toEqual(DEFAULT_EXPERIENCE_CONFIG)
    expect(resolveExperienceConfig({
      brandName: 'PandaAI Pro', markText: 'PA', primaryLight: '#123456', primaryDark: 'rgb(1, 2, 3)',
      quickTasks: ['任务一', '', 7, '任务二'],
    })).toMatchObject({ brandName: 'PandaAI Pro', markText: 'PA', primaryLight: '#123456', primaryDark: 'rgb(1, 2, 3)', heroHeadline: '让世界看见你的alpha', quickTasks: ['任务一', '任务二'] })
  })

  it('rejects unsafe color strings and bounds public copy', () => {
    const config = resolveExperienceConfig({ primaryLight: 'red; background:url(bad)', brandName: 'x'.repeat(100), quickTasks: [] })
    expect(config.primaryLight).toBe(DEFAULT_EXPERIENCE_CONFIG.primaryLight)
    expect(config.brandName).toHaveLength(40)
    expect(config.quickTasks).toEqual(DEFAULT_EXPERIENCE_CONFIG.quickTasks)
  })

  it('renders the supplied artwork and configurable wordmark', () => {
    const mark = PandaAIBrandMark({ size: 32, markText: 'PA' })
    expect(mark.props['aria-label']).toBe('PandaAI')
    expect(mark.props.src).toMatch(/^data:image\/svg\+xml(?:;base64,|,)/u)
    expect(PandaAIBrandName({ brandName: 'PandaAI Pro' }).props.children).toBe('PandaAI Pro')
  })
})
