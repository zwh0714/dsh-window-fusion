/**
 * DSH 插件入口：托管「窗口融合」伴生进程。
 *
 * 为什么不传 --pid：
 *   插件跑在宿主（Node）进程里，而 DSH 的窗口属于 Electron 主进程，
 *   两者 pid 不一定相同。按 pid 找窗口会找不到，然后静默退出。
 *   所以交给 dsh_host.py 自己按进程名 + 面积探测主窗口。
 *
 * 为什么把子进程输出写文件：
 *   pythonw 没有控制台，出错时什么都看不到。日志是唯一线索。
 *
 * 伴生进程解析顺序：
 *   1. config.sidecar（绝对路径，显式覆盖）
 *   2. 插件自带的 runtime/dsh_host.py（打包自包含）
 *   3. 旧布局：插件上级目录的 dsh_host.py（开发期源码并排摆放）
 */
import { spawn } from 'node:child_process'
import { existsSync, mkdirSync, openSync, closeSync, writeSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

export const name = 'dsh-window-fusion'
export const description =
  '把其它 AI 客户端窗口融合进 DSH 主窗口，顶部只留一个白色小突起用于切换'

const HERE = path.dirname(fileURLToPath(import.meta.url))
const PLUGIN_ROOT = path.resolve(HERE, '..')

function logPath() {
  const base = process.env.LOCALAPPDATA || process.env.HOME || '.'
  const dir = path.join(base, 'AIWindowFusion')
  try { mkdirSync(dir, { recursive: true }) } catch { /* 已存在 */ }
  return path.join(dir, 'plugin.log')
}

/** 解析伴生脚本绝对路径；找不到返回 null。 */
function resolveSidecar(configured) {
  const candidates = [
    configured,
    path.join(PLUGIN_ROOT, 'runtime', 'dsh_host.py'),
    path.resolve(HERE, '..', '..', 'dsh_host.py'),
  ].filter(Boolean)
  for (const cand of candidates) {
    if (existsSync(cand)) return path.resolve(cand)
  }
  return null
}

/**
 * 解释器候选列表：pythonw 无控制台优先；缺失时退回 python，再退回 py launcher。
 * spawn 失败（ENOENT）时由 start() 依次尝试下一个。
 */
function interpreterCandidates(configured) {
  if (configured) return [{ command: configured, args: [] }]
  return [
    { command: 'pythonw.exe', args: [] },
    { command: 'python.exe', args: [] },
    { command: 'py.exe', args: ['-3w'] },
  ]
}

/** @param {any} ctx cordis 上下文 */
export function apply(ctx, config = {}) {
  const opts = {
    autostart: true,
    ...config,
  }
  const sidecar = resolveSidecar(config.sidecar)
  const interpreters = interpreterCandidates(config.python)

  const log = (...a) => {
    const line = `[plugin] ${a.join(' ')}`
    try { ctx.logger?.info?.(line) } catch { /* 忽略 */ }
    try {
      const fd = openSync(logPath(), 'a')
      try {
        writeSync(fd, `${new Date().toISOString()} ${line}\n`)
      } finally { closeSync(fd) }
    } catch { /* 日志不重要 */ }
  }

  if (!opts.autostart) {
    log('window-fusion: autostart 关闭')
    return
  }

  if (!sidecar) {
    log('window-fusion: 找不到 dsh_host.py，已跳过。检查 runtime 目录是否随插件安装。')
    return
  }

  const sidecarDir = path.dirname(sidecar)
  let child = null
  let fd = null
  try {
    fd = openSync(logPath(), 'a')
  } catch {
    fd = null
  }

  const start = () => {
    if (child) return
    let tried = 0
    const attempt = () => {
      if (child || tried >= interpreters.length) return
      const it = interpreters[tried++]
      try {
        const args = [...it.args, sidecar]
        child = spawn(it.command, args, {
          cwd: sidecarDir,
          env: { ...process.env, PYTHONPATH: sidecarDir },
          stdio: fd === null ? 'ignore' : ['ignore', fd, fd],
          windowsHide: true,
          detached: false,
        })
        child.on('error', (e) => {
          log(`window-fusion: ${it.command} 启动失败 ${e?.code || e}，尝试下一个解释器`)
          child = null
          attempt()
        })
        child.on('exit', (code) => {
          log(`window-fusion: 伴生进程退出 code=${code}`)
          child = null
        })
        log(`window-fusion: 伴生进程 pid=${child.pid} 解释器=${it.command} sidecar=${sidecar}`)
      } catch (err) {
        log(`window-fusion: 启动异常 ${err}`)
        child = null
        attempt()
      }
    }
    attempt()
  }

  // 故意不杀：DSH 重启时旧窗口没了，但伴生进程会自己找新窗口重新挂上。
  // 杀掉它反而会让胶囊在每次重启后消失。
  const stop = () => { child = null }

  start()
  ctx.on?.('dispose', stop)
}

export default { name, description, apply, applyConfig: { autostart: true } }
