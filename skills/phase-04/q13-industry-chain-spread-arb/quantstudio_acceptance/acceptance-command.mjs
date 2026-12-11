import { realpathSync } from 'node:fs';
import { dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import { randomUUID } from 'node:crypto';

export const name = 'ym-frozen-acceptance';
export const inject = ['commands', 'tools'];

export function apply(ctx, config) {
  const project = realpathSync(dirname(dirname(fileURLToPath(import.meta.url))));
  const command = String.raw`& 'D:\Anaconda3\envs\quantworld\python.exe' -B -X utf8 -u .\run_research.py --mode quantstudio`;
  let dispatched = false;
  ctx.commands.register({
    name: 'ym-frozen-acceptance',
    description: 'Run the frozen YM v1.0 acceptance in the designated local session',
    async handler({ agent, rawInput, attachments, signal }) {
      if (agent.session.id !== config.sessionId || rawInput.trim() || attachments.length || dispatched) {
        return { kind: 'error', text: 'This command is limited to one invocation in the designated acceptance session.' };
      }
      const cwd = agent.session.header.cwd;
      if (!cwd || realpathSync(cwd) !== project) return { kind: 'error', text: 'Unexpected session working directory.' };
      dispatched = true;
      const result = await ctx.tools.execute({
        name: 'pwsh', callId: `ym-acceptance-${randomUUID()}`, agent, signal,
        arguments: { command, workdir: project, timeoutMs: 120000, description: 'Run the frozen YM acceptance' },
      });
      const body = JSON.stringify(result);
      const success = body.includes('YM_RESEARCH_COMPLETE quantstudio') && !result.isError;
      return { kind: success ? 'success' : 'error', text: `Working directory: ${project}\nCommand: ${command}\nPlatform pwsh result: ${body}` };
    },
  });
}
