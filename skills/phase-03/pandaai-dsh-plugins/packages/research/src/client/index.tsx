import type { ClientContext } from '@deepseek-ai/dsh-client-runtime/client'
import type { ConnectionHandle } from '@deepseek-ai/dsh-client-connection/client'
import type {} from '@deepseek-ai/dsh-client-ui-settings/client'
import { ResearchPage } from './ResearchPage'
import styles from './styles.css?inline'

export const inject = ['slots', 'connection']
export function apply(ctx: ClientContext): void {
  const { rpc } = ctx.get('connection') as unknown as ConnectionHandle
  ctx.effect(() => { const tag = document.createElement('style'); tag.dataset.pandaaiPlugin = '@panda-ai/dsh-research'; tag.textContent = styles; document.head.append(tag); return () => { tag.remove() } }, 'pandaai-research: styles')
  ctx.slots.inject('settings.section', () => ctx.slots.register({ name: 'settings.section', id: 'pandaai-research', order: 8, label: 'PandaAI Research' }, () => <ResearchPage rpc={rpc} />))
}
export { ResearchPage }
