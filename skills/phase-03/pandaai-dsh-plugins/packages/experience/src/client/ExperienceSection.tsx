import { useState } from 'react'
import { PANDAAI_LOGO_URL } from './Brand'
import type { PandaAIExperienceConfig } from './config'

export function ExperienceSection({ config }: { config: PandaAIExperienceConfig }) {
  const [message, setMessage] = useState('')
  const copy = (task: string): void => {
    if (navigator.clipboard === undefined) {
      setMessage('当前浏览器不支持剪贴板，请手动复制任务提示词。')
      return
    }
    void navigator.clipboard.writeText(task)
      .then(() => { setMessage('任务提示词已复制，可粘贴到新会话。') })
      .catch(() => { setMessage('复制失败，请手动复制任务提示词。') })
  }
  return <section className="pandaai-experience-page">
    <header><span><img src={PANDAAI_LOGO_URL} alt="" /></span><div><h2>PandaAI Experience</h2><p>{config.welcome}</p></div></header>
    <h3>常用金融任务</h3><div className="pandaai-quick-tasks">{config.quickTasks.map(task => <button type="button" key={task} onClick={() => { copy(task) }}>{task}</button>)}</div>
    {message !== '' && <p role="status">{message}</p>}
    <details><summary>当前运行时品牌配置</summary><dl><dt>品牌名</dt><dd>{config.brandName}</dd><dt>浅色主色</dt><dd><code>{config.primaryLight}</code></dd><dt>深色主色</dt><dd><code>{config.primaryDark}</code></dd></dl></details>
    <p className="pandaai-experience-note">当前版本仅修改可卸载的运行时品牌区域。浏览器标题、favicon 与 PWA 元数据需要独立 PandaAI Web 分发版。</p>
  </section>
}
