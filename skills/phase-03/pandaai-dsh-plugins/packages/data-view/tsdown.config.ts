import { defineConfig } from 'tsdown'
import { dshClientPackage } from '../../build/dsh-package.ts'
export default defineConfig(dshClientPackage({
  id: '@panda-ai/dsh-data-view',
  clientEntry: 'src/client/index.tsx',
  sourceEntry: 'src/client/index.tsx',
  external: [
    '@deepseek-ai/dsh-client-connection/client',
    '@deepseek-ai/dsh-client-ui-settings/client',
    '@deepseek-ai/dsh-client-ui-tool/client',
  ],
}))
