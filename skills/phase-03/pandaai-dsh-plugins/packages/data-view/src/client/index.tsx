import type { ClientContext } from '@deepseek-ai/dsh-client-runtime/client'
import type { ConnectionHandle } from '@deepseek-ai/dsh-client-connection/client'
import type {} from '@deepseek-ai/dsh-client-ui-settings/client'
import type {} from '@deepseek-ai/dsh-client-ui-tool/client'
import { PANDAAI_DATA_TOOL_NAMES } from './tool-names'
import { PandaDataToolView } from './PandaDataToolView'
import { DataViewSettings } from './DataViewSettings'
import styles from './styles.css?inline'

export const inject = ['slots', 'connection']

export function apply(ctx: ClientContext): void {
  const { rpc } = ctx.get('connection') as unknown as ConnectionHandle
  ctx.effect(() => {
    const tag = document.createElement('style')
    tag.dataset.pandaaiPlugin = '@panda-ai/dsh-data-view'
    tag.textContent = styles
    document.head.append(tag)
    return () => { tag.remove() }
  }, 'pandaai-data-view: styles')
  ctx.slots.inject('settings.section', () => ctx.slots.register({
    name: 'settings.section', id: 'pandaai-data-view', order: 7, label: 'PandaAI Data View',
  }, () => <DataViewSettings rpc={rpc} />))
  ctx.slots.inject('tool.call.toolview', function* () {
    for (const key of PANDAAI_DATA_TOOL_NAMES) {
      yield ctx.slots.register({ name: 'tool.call.toolview', key }, props => <PandaDataToolView {...props} rpc={rpc} />)
    }
  })
}

export { DataViewSettings, PandaDataToolView }
export * from './data-model'
