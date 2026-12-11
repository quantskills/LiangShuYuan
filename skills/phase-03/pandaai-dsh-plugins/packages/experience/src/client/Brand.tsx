import type { HeroBrandMarkOwnerProps } from '@deepseek-ai/dsh-client-ui-conversation/client'
import type { SidebarBrandMarkOwnerProps } from '@deepseek-ai/dsh-client-ui-sidebar/client'
import logoUrl from './assets/pandaai-logo.svg?data-url'

type PandaAIBrandMarkProps = HeroBrandMarkOwnerProps & SidebarBrandMarkOwnerProps
export const PANDAAI_LOGO_URL = logoUrl

/** PandaAI artwork used by the sidebar and conversation hero brand slots. */
export function PandaAIBrandMark({ size, className }: PandaAIBrandMarkProps & { markText?: string }) {
  const classes = ['pandaai-brand-mark', className].filter(Boolean).join(' ')
  return (
    <img
      aria-label="PandaAI"
      className={classes}
      height={size}
      role="img"
      src={PANDAAI_LOGO_URL}
      style={{ height: size, width: size }}
      width={size}
    >
    </img>
  )
}

/** PandaAI wordmark for the sidebar brand-name slot. */
export function PandaAIBrandName({ brandName = 'PandaAI' }: { brandName?: string }) {
  return <span className="pandaai-brand-name">{brandName}</span>
}
