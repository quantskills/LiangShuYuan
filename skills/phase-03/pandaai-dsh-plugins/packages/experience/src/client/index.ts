/** PandaAI runtime brand and theme occupants for DSH Web. */

import type { ClientContext } from '@deepseek-ai/dsh-client-runtime/client'
import type {} from '@deepseek-ai/dsh-client-ui-conversation/client'
import type {} from '@deepseek-ai/dsh-client-ui-sidebar/client'
import type {} from '@deepseek-ai/dsh-client-ui-theme/client'
import type {} from '@deepseek-ai/dsh-client-ui-settings/client'
import { createElement } from 'react'
import { PandaAIBrandMark, PandaAIBrandName } from './Brand'
import { resolveExperienceConfig } from './config'
import { ExperienceSection } from './ExperienceSection'
import backgroundUrl from './assets/pandaai.webp?data-url'
import { installHeroHeadline } from './hero'
import styles from './styles.css?inline'

/** Required Client services. */
export const inject = ['slots', 'theme']

function installStyles(): () => void {
  if (typeof document === 'undefined') return () => {}
  const tag = document.createElement('style')
  tag.dataset.pandaaiPlugin = '@panda-ai/dsh-experience'
  tag.textContent = `${styles}\n:root{--pandaai-experience-background-image:url("${backgroundUrl}")}`
  document.head.append(tag)
  return () => { tag.remove() }
}

/** Register PandaAI brand slots and a reversible theme-token layer. */
export function apply(ctx: ClientContext): void {
  const config = resolveExperienceConfig(typeof window === 'undefined' ? undefined : window.__PANDAAI_EXPERIENCE_CONFIG__)
  const BrandMark = (props: Parameters<typeof PandaAIBrandMark>[0]) => PandaAIBrandMark({ ...props, markText: config.markText })
  const BrandName = () => PandaAIBrandName({ brandName: config.brandName })
  ctx.effect(installStyles, 'pandaai-experience: styles')
  ctx.effect(() => installHeroHeadline(config.heroHeadline), 'pandaai-experience: hero headline')
  ctx.effect(() => ctx.theme.overrideTokens('@panda-ai/dsh-experience', {
    '--dsw-alias-brand-primary': { light: config.primaryLight, dark: config.primaryDark },
    '--dsw-alias-state-success-primary': { light: '#087f5b', dark: '#63e6be' },
    '--dsw-specific-sidebar-fill': { light: '#f3faf7', dark: '#10241e' },
  }), 'pandaai-experience: theme tokens')

  ctx.slots.inject('sidebar.brand.mark', () =>
    ctx.slots.inject('sidebar.brand.name', () =>
      ctx.slots.inject('conversation.hero.brand.mark', function* () {
        yield ctx.slots.register({ name: 'sidebar.brand.mark', priority: -100 }, BrandMark)
        yield ctx.slots.register({ name: 'sidebar.brand.name', priority: -100 }, BrandName)
        yield ctx.slots.register({ name: 'conversation.hero.brand.mark', priority: -100 }, BrandMark)
      })))
  ctx.slots.inject('settings.section', () => ctx.slots.register({
    name: 'settings.section', id: 'pandaai-experience', order: 9, label: 'PandaAI Experience',
  }, () => createElement(ExperienceSection, { config })))
}

export { PandaAIBrandMark, PandaAIBrandName } from './Brand'
export { DEFAULT_EXPERIENCE_CONFIG, resolveExperienceConfig } from './config'
