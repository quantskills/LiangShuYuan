import { defineConfig } from 'tsdown'
import { dshClientPackage } from '../../build/dsh-package.ts'

export default defineConfig(dshClientPackage({
  id: '@panda-ai/dsh-suite',
  external: [
    '@deepseek-ai/dsh-client-connection/client',
    '@deepseek-ai/dsh-client-ui-conversation/client',
    '@deepseek-ai/dsh-client-ui-settings/client',
    '@deepseek-ai/dsh-client-ui-sidebar/client',
    '@deepseek-ai/dsh-client-ui-theme/client',
  ],
}))
