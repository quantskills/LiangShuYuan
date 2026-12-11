import { defineConfig } from 'tsdown'
import { nodeLibrary } from '../../build/dsh-package.ts'
export default defineConfig(nodeLibrary())
