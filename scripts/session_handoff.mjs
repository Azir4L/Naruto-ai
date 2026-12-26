#!/usr/bin/env node
/**
 * session_handoff.mjs —— 把 DSH 会话日志（session.v4.jsonl.zstd）压成一份可交接的 markdown。
 *
 * 为什么需要它：上下文满了换新会话时，人肉"复述上次干了啥"必然漏。会话日志本身是
 * 唯一的无损真源（%USERPROFILE%\.dsh\sessions\<cwd-编码>\<session-id>\session.v4.jsonl.zstd），
 * 但 60MB+ / 6万+ 事件不可能塞进新会话。这个脚本只抽"接手要用"的那几类事实：
 *   目标(goal) / 待办(todo) / 最后 N 轮用户原话 / 助手结论 / 最近改动文件 /
 *   失败原因 / 交付物 / 团队任务 / token 峰值。
 *
 * 用法（本机 node 自带 zstd，无需额外依赖）：
 *   %USERPROFILE%\.dsh\runtime\node\node.exe scripts\session_handoff.mjs ^
 *       --session <session-id | 目录 | .zstd 路径> [--turns 6] [--out HANDOFF.md]
 *
 * 不给 --session 时，取"最近修改的那个会话"（不区分工作目录）。
 * 不给 --out 时打印到 stdout。
 */
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import zlib from 'node:zlib'
import readline from 'node:readline'

const SESSIONS_ROOT = process.env.DSH_SESSIONS_ROOT
  ?? path.join(os.homedir(), '.dsh', 'sessions')

function parseArgs(argv) {
  const out = { turns: 6, out: undefined, session: undefined }
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i]
    if (a === '--session') out.session = argv[++i]
    else if (a === '--out') out.out = argv[++i]
    else if (a === '--turns') out.turns = Number(argv[++i]) || 6
    else if (a === '--help' || a === '-h') { console.log('see header comment'); process.exit(0) }
  }
  return out
}

function findLatestSessionFile() {
  let best
  const walk = dir => {
    let entries
    try { entries = fs.readdirSync(dir, { withFileTypes: true }) } catch { return }
    for (const e of entries) {
      const p = path.join(dir, e.name)
      if (e.isDirectory()) walk(p)
      else if (e.name === 'session.v4.jsonl.zstd') {
        const st = fs.statSync(p)
        if (best === undefined || st.mtimeMs > best.mtimeMs) best = { file: p, mtimeMs: st.mtimeMs }
      }
    }
  }
  walk(SESSIONS_ROOT)
  return best?.file
}

function resolveSessionFile(spec) {
  if (spec === undefined) return findLatestSessionFile()
  if (fs.existsSync(spec)) {
    const st = fs.statSync(spec)
    if (st.isFile()) return spec
    return path.join(spec, 'session.v4.jsonl.zstd')
  }
  // 当 id 处理：在 sessions 根下按目录名匹配
  let hit
  const walk = dir => {
    let entries
    try { entries = fs.readdirSync(dir, { withFileTypes: true }) } catch { return }
    for (const e of entries) {
      if (!e.isDirectory()) continue
      const p = path.join(dir, e.name)
      if (e.name === spec || e.name === `session-${spec}`) {
        const f = path.join(p, 'session.v4.jsonl.zstd')
        if (fs.existsSync(f)) { hit = f; return }
      }
      walk(p)
      if (hit) return
    }
  }
  walk(SESSIONS_ROOT)
  return hit
}

const textOf = content => {
  if (typeof content === 'string') return content
  if (!Array.isArray(content)) return ''
  return content.filter(p => p && p.type === 'text').map(p => p.text).join('\n')
}

function clip(s, n) {
  s = String(s ?? '').replace(/\s+$/u, '')
  return s.length > n ? s.slice(0, n) + ' …' : s
}

async function main() {
  const args = parseArgs(process.argv.slice(2))
  const file = resolveSessionFile(args.session)
  if (!file || !fs.existsSync(file)) {
    console.error(`session file not found for: ${args.session ?? '(latest)'} under ${SESSIONS_ROOT}`)
    process.exit(2)
  }
  const stat = fs.statSync(file)
  const rs = fs.createReadStream(file).pipe(zlib.createZstdDecompress())
  const rl = readline.createInterface({ input: rs, crlfDelay: Infinity })

  const acc = {
    meta: undefined, title: undefined, model: undefined,
    goal: undefined, todo: undefined, team: [],
    user: [], assistant: [], files: [], deliverables: [],
    errors: [], turnEnds: {}, peak: { inputTokens: 0, totalTokens: 0 },
    counts: {}, firstTime: undefined, lastTime: undefined, lines: 0,
  }

  let currentTurn    // turn/start 里带 turn 号，user/assistant 事件本身不带
  for await (const line of rl) {
    if (!line) continue
    acc.lines++
    let o
    try { o = JSON.parse(line) } catch { continue }
    const d = o.data ?? {}
    if (o.type === 'turn/start') currentTurn = d.turn
    acc.counts[o.type] = (acc.counts[o.type] ?? 0) + 1
    if (typeof o.time === 'number') {
      acc.firstTime ??= o.time
      acc.lastTime = o.time
    }
    switch (o.type) {
      case 'session':
        // 首行 session 记录把字段放在顶层，不在 data 里
        acc.meta = { id: o.id, cwd: o.cwd, preset: o.agentPreset, createdAt: o.createdAt }
        break
      case 'session/title':
        acc.title = d.title
        break
      case 'model/selection':
        acc.model = `${d.provider}/${d.model}${d.reasoningEffort ? ` (${d.reasoningEffort})` : ''}`
        break
      case 'goal/change':
        acc.goal = { seq: o.seq, op: d.operation, phase: d.goal?.phase, revision: d.goal?.revision, round: d.round, maxRounds: d.goal?.maxGoalRounds, objective: d.goal?.objective }
        break
      case 'todo/write':
        acc.todo = d.todos ?? []
        break
      case 'team/task':
        acc.team.push(d.task)
        break
      case 'user/message': {
        const s = textOf(d.content).trim()
        // 过滤纯运行时噪声（时间戳行、"继续"这类空转指令）
        if (!s || s === '继续' || s.includes('MNEMON RUNTIME MEMORY SNAPSHOT')) break
        // 后台 job / 子 agent 完成通知是系统注入，不是用户指令
        if (/^Time sampled while preparing turn/.test(s)) break
        if (/^(Background subagent|background job )/.test(s)) break
        // 团队/子 agent 回传也走 user/message 通道，但它们不是用户指令
        if (/^Team message from /.test(s)) break
        acc.user.push({ seq: o.seq, turn: currentTurn, s })
        break
      }
      case 'assistant/message': {
        const s = textOf(d.message?.content).trim()
        const u = d.usage
        if (u) {
          acc.peak.inputTokens = Math.max(acc.peak.inputTokens, u.inputTokens ?? 0)
          acc.peak.totalTokens = Math.max(acc.peak.totalTokens, u.totalTokens ?? 0)
        }
        if (s) acc.assistant.push({ seq: o.seq, turn: currentTurn, s })
        break
      }
      case 'tool/call': {
        const name = d.name
        if (name === 'write' || name === 'edit') {
          try {
            const a = JSON.parse(d.arguments ?? '{}')
            if (a.file_path) acc.files.push({ seq: o.seq, name, path: a.file_path })
          } catch {}
        }
        break
      }
      case 'turn/end': {
        const kind = d.reason?.kind ?? 'unknown'
        acc.turnEnds[kind] = (acc.turnEnds[kind] ?? 0) + 1
        if (kind === 'error') acc.errors.push({ seq: o.seq, turn: currentTurn, msg: String(d.reason?.error?.message ?? '') })
        break
      }
      case 'deliverables/presented':
        for (const f of d.files ?? []) acc.deliverables.push(f)
        break
    }
  }

  // 去重：同一路径只留最后一次写
  const lastWrite = new Map()
  for (const f of acc.files) lastWrite.set(f.path, f)
  const writtenFiles = [...lastWrite.values()].slice(-25).reverse()

  const fmtTime = ms => (ms ? new Date(ms).toLocaleString('zh-CN', { hour12: false }) : '?')
  const L = []
  L.push(`# 会话交接：${acc.title ?? '(无标题)'}`)
  L.push('')
  L.push(`> 自动抽取自 \`${file}\`（${(stat.size / 1048576).toFixed(1)} MB，${acc.lines} 事件行）。`)
  L.push(`> 生成时间 ${fmtTime(Date.now())}；日志覆盖 ${fmtTime(acc.firstTime)} → ${fmtTime(acc.lastTime)}。`)
  L.push('')
  L.push('## 1 会话身份')
  L.push('')
  L.push('| 项 | 值 |')
  L.push('|---|---|')
  L.push(`| session id | \`${acc.meta?.id ?? '?'}\` |`)
  L.push(`| 工作目录 | \`${acc.meta?.cwd ?? '?'}\` |`)
  L.push(`| agent preset | \`${acc.meta?.preset ?? '?'}\` |`)
  L.push(`| 最后模型 | \`${acc.model ?? '?'}\` |`)
  L.push(`| token 峰值 | input ${acc.peak.inputTokens} / total ${acc.peak.totalTokens} |`)
  L.push(`| 轮次结果 | ${Object.entries(acc.turnEnds).map(([k, v]) => `${k}=${v}`).join('，')} |`)
  L.push('')

  if (acc.goal) {
    L.push('## 2 目标（goal）最新状态')
    L.push('')
    L.push(`- operation=\`${acc.goal.op}\` phase=\`${acc.goal.phase}\` revision=${acc.goal.revision} round=${acc.goal.round}/${acc.goal.maxRounds}`)
    L.push('')
    L.push('```text')
    L.push(clip(acc.goal.objective ?? '', 1600))
    L.push('```')
    L.push('')
  }

  if (acc.todo?.length) {
    L.push('## 3 待办（todo_write 最后一次）')
    L.push('')
    for (const t of acc.todo) L.push(`- [${t.status === 'completed' ? 'x' : t.status === 'in_progress' ? '~' : ' '}] ${t.content}`)
    L.push('')
  }

  const errs = acc.errors.slice(-3)
  if (errs.length) {
    L.push('## 4 中断原因（最后 3 条 turn/end=error）')
    L.push('')
    for (const e of errs) L.push(`- turn ${e.turn}：\`${clip(e.msg, 500)}\``)
    L.push('')
  }

  if (writtenFiles.length) {
    L.push('## 5 最近改动的文件（按写序倒排）')
    L.push('')
    for (const f of writtenFiles) L.push(`- \`${f.path}\`（${f.name}）`)
    L.push('')
  }

  if (acc.deliverables.length) {
    L.push('## 6 已交付物')
    L.push('')
    for (const f of acc.deliverables.slice(-10)) L.push(`- \`${f.path}\`${f.description ? ` —— ${f.description}` : ''}`)
    L.push('')
  }

  if (acc.team.length) {
    const last = new Map()
    for (const t of acc.team) if (t?.id) last.set(t.id, t)
    L.push('## 7 团队任务板（每 id 最后状态）')
    L.push('')
    for (const t of last.values()) L.push(`- \`${t.id}\` [${t.status ?? '?'}] ${clip(t.subject ?? '', 120)}`)
    L.push('')
  }

  const userTail = acc.user.slice(-args.turns)
  if (userTail.length) {
    L.push(`## 8 用户最后 ${userTail.length} 条实质指令（原话）`)
    L.push('')
    for (const u of userTail) {
      L.push(`### turn ${u.turn ?? '?'}（seq ${u.seq}）`)
      L.push('')
      L.push('```text')
      L.push(clip(u.s, 1200))
      L.push('```')
      L.push('')
    }
  }

  const asstTail = acc.assistant.slice(-args.turns * 2)
  if (asstTail.length) {
    L.push(`## 9 助手最后的结论/进展`)
    L.push('')
    for (const a of asstTail) L.push(`- （turn ${a.turn ?? '?'}）${clip(a.s, 400)}`)
    L.push('')
  }

  L.push('## 10 接手须知')
  L.push('')
  L.push('- 上表"最近改动文件"是**已落盘**的，先 `read` 这些文件确认现状，不要重做。')
  L.push('- "中断原因"若与上下文压缩/网关有关，先确认服务在跑再继续，别当成代码 bug 修。')
  L.push('- 需要日志里没抽到的东西（某条工具原始输出），用 `read` 那条事件的 seq 去日志里翻，或直接问用户。')
  L.push('')

  const md = L.join('\n')
  if (args.out) {
    fs.writeFileSync(args.out, md, 'utf8')
    console.error(`written: ${args.out} (${md.length} chars)`)
  } else {
    process.stdout.write(md)
  }
}

await main()



