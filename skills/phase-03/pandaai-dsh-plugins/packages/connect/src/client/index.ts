import type { ClientContext } from '@deepseek-ai/dsh-client-runtime/client'
import type { ConnectionHandle } from '@deepseek-ai/dsh-client-connection/client'
import type {} from '@deepseek-ai/dsh-client-ui-settings/client'
import { ConnectSection } from './ConnectSection'
import styles from './styles.css?inline'

export const inject = ['slots', 'connection']

function installStyles(): () => void {
  const tag = document.createElement('style')
  tag.dataset.pandaaiPlugin = '@panda-ai/dsh-connect'
  tag.textContent = styles
  document.head.append(tag)
  return () => { tag.remove() }
}

export function apply(ctx: ClientContext): void {
  const { rpc } = ctx.get('connection') as unknown as ConnectionHandle
  ctx.effect(installStyles, 'pandaai-connect: styles')
  const Page = (): ReturnType<typeof ConnectSection> => ConnectSection({ rpc })
  ctx.slots.inject('settings.section', () => ctx.slots.register({
    name: 'settings.section', id: 'pandaai-connect', order: 6, label: 'PandaAI Connect',
  }, Page))
}

export { ConnectSection }
