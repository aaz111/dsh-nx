/**
 * Host half of the dsh-nx sidebar panel.
 *
 * The browser cannot talk to the NX bridge directly: the bridge is a file-based
 * request/response channel owned by this process. So this module publishes two
 * plain HTTP routes on the host's web server and the client panel polls them:
 *
 *   GET  /dsh-nx/state    bridge status, open parts, recent artefacts
 *   POST /dsh-nx/action   run one whitelisted bridge command
 *
 * Both are read-mostly: the state route never starts NX (a cold start is ~25 s
 * and a panel opening is not a reason to pay it), it only reports what the
 * bridge already knows. `?probe=1` asks NX for a live answer when the panel
 * explicitly refreshes.
 */

import { spawn } from 'node:child_process'
import { existsSync, readdirSync } from 'node:fs'
import { copyFile, mkdir, readdir, readFile, stat, unlink, writeFile } from 'node:fs/promises'
import { homedir, tmpdir } from 'node:os'
import { basename, dirname, extname, join, resolve } from 'node:path'

/** Commands the panel may fire. Motion and raw `exec` stay out on purpose. */
const PANEL_COMMANDS = new Set([
  'status',
  'open',
  'info',
  'measure',
  'save',
  'export',
  'drawing',
  'pdf',
  'annotate',
  'faces',
  'asm_list',
  'asm_bom',
  'asm_clearance',
  'layers',
  'refset',
  // Drafting and assembly paperwork: the buttons that actually hand the user a file.
  'bom_table',
  'batch_drawings',
  'section_view',
  'note',
  'explode',
])

/** Artefact extensions worth listing in the panel. */
const ARTEFACT = /\.(prt|step|stp|iges|igs|stl|pdf|csv|png|svg|json|bdf|f06)$/i

/** Formats the panel can turn into a mesh preview. */
const MAX_BODY = 64 * 1024

function send(res, status, payload) {
  const body = typeof payload === 'string' ? payload : JSON.stringify(payload)
  res.statusCode = status
  res.setHeader('content-type', 'application/json; charset=utf-8')
  res.setHeader('cache-control', 'no-store')
  res.end(body)
}

async function readBody(req) {
  const chunks = []
  let size = 0
  for await (const chunk of req) {
    size += chunk.length
    if (size > MAX_BODY) throw new Error('request body too large')
    chunks.push(chunk)
  }
  if (!size) return {}
  return JSON.parse(Buffer.concat(chunks).toString('utf8'))
}

/** Hosts that count as "this machine" for the same-origin check. */
const LOOPBACK_HOSTS = new Set(['127.0.0.1', 'localhost', '[::1]', '::1'])

/**
 * Reject a request that did not come from the DSH page itself.
 *
 * These routes can start NX, open parts and write files, and they listen on the loopback
 * interface — but so does every other process on the machine, and a web page the user
 * happens to have open can POST to 127.0.0.1 too. Two cheap checks close that:
 *
 *   - a non-loopback Host header means a DNS-rebinding page is pretending to be us;
 *   - an Origin (or Referer) that names a different site means cross-site POST.
 *
 * Requests without either header are allowed: the panel's own fetches, the CLI and curl
 * send neither, and refusing them would break normal use without stopping an attacker who
 * can already run code on the machine.
 */
function sameOrigin(req) {
  const host = String(req.headers.host ?? '')
  const hostname = host.replace(/:\d+$/, '').toLowerCase()
  if (hostname && !LOOPBACK_HOSTS.has(hostname)) return false
  const origin = req.headers.origin ?? req.headers.referer ?? ''
  if (!origin) return true
  try {
    const source = new URL(origin)
    return LOOPBACK_HOSTS.has(source.hostname.toLowerCase())
  }
  catch {
    return false
  }
}

/** Folders the artefact scan skips: caches and scratch, never deliverables. */
const SKIP_DIRS = new Set(['preview', '__pycache__', 'node_modules', 'fe', 'fe2', 'cae', 'report'])

/**
 * Newest artefacts under `base`, at most `depth` directories down. Missing
 * directories are not an error: a fresh install has produced nothing yet.
 */
async function recentArtefacts(base, limit = 12, depth = 3) {
  const found = []
  async function walk(dir, level) {
    let entries
    try {
      entries = await readdir(dir, { withFileTypes: true })
    } catch {
      return
    }
    for (const entry of entries) {
      const full = join(dir, entry.name)
      if (entry.isDirectory()) {
        if (level < depth && !entry.name.startsWith('.') && !SKIP_DIRS.has(entry.name)) {
          await walk(full, level + 1)
        }
        continue
      }
      // Scratch files (thumbnail renders, probe output) start with an underscore.
      if (entry.name.startsWith('_')) continue
      if (!ARTEFACT.test(entry.name)) continue
      try {
        const info = await stat(full)
        found.push({ path: full, name: entry.name, bytes: info.size, modified: info.mtimeMs })
      } catch {
        // raced with a writer; skip it
      }
    }
  }
  await walk(base, 0)
  found.sort((a, b) => b.modified - a.modified)
  return found.slice(0, limit)
}

/**
 * Register the panel routes.
 *
 * @param {object} options
 * @param {object} options.webServer  host `ctx.webServer` (the browser carrier)
 * @param {object} options.bridge  the NxBridge instance the tools share
 * @param {string} options.outputDir  folder the panel lists artefacts from
 * @returns {() => void} disposer removing both routes
 */
/**
 * Native Windows "open file" dialog for a .prt, so the panel never asks the user to type a
 * path by hand. Resolves to the picked path, or '' when the dialog is cancelled.
 *
 * The path travels through a UTF-8 file instead of stdout: the console code page turned a
 * Chinese file name into ???? on the way back. powershell.exe (5.1) is used rather than pwsh 7
 * because Windows Forms needs an STA thread and the 5.1 host starts one by default.
 */
async function pickPartFile() {
  const outFile = join(tmpdir(), `dsh-nx-pick-${process.pid}-${Date.now()}.txt`)
  try {
    await writeFile(outFile, '', 'utf8')
  } catch (error) {
    throw error
  }
  const script = [
    'Add-Type -AssemblyName System.Windows.Forms | Out-Null',
    '$dlg = New-Object System.Windows.Forms.OpenFileDialog',
    "$dlg.Title = '选择 NX 零件 (.prt)'",
    "$dlg.Filter = 'NX 零件 (*.prt)|*.prt|所有文件 (*.*)|*.*'",
    '$dlg.Multiselect = $false',
    '$dlg.RestoreDirectory = $true',
    "if ($dlg.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK) { [System.IO.File]::WriteAllText($env:DSH_NX_PICK_OUT, $dlg.FileName, (New-Object System.Text.UTF8Encoding $false)) }",
    '$dlg.Dispose()',
  ].join('; ')
  await new Promise((resolvePromise, reject) => {
    let child
    try {
      child = spawn('powershell.exe', ['-NoProfile', '-STA', '-Command', script], {
        windowsHide: true,
        stdio: ['ignore', 'ignore', 'ignore'],
        env: Object.assign({}, process.env, { DSH_NX_PICK_OUT: outFile }),
      })
    } catch (error) {
      reject(error)
      return
    }
    child.on('error', reject)
    child.on('close', () => resolvePromise())
  })
  let picked = ''
  try {
    picked = (await readFile(outFile, 'utf8')).replace(/^\uFEFF/, '').trim()
  } catch {
    picked = ''
  }
  try {
    await unlink(outFile)
  } catch {
    /* the temp file is harmless; a failed cleanup must not fail the pick */
  }
  return picked
}

/** gb-drawing-kit availability (same discovery as python/kit_draw.py). Cached 60 s. */
let _kitProbe = { at: 0, value: null }

function _kitScriptsRoots() {
  const roots = []
  const env = process.env.GB_DRAWING_KIT_HOME || process.env.DSH_GB_KIT
  if (env) roots.push(env)
  const home = homedir()
  roots.push(join(home, '.dsh', 'skills', 'gb-drawing-kit'))
  roots.push(join(home, '.dsh', 'skills', 'gb-drawing-kit', 'scripts'))
  return roots
}

function _kitPythonCandidates() {
  const out = []
  const env = process.env.GB_DRAWING_KIT_PYTHON || process.env.DSH_GB_KIT_PYTHON
  if (env) out.push(env)
  const home = homedir()
  out.push(join(home, '.dsh', 'skills', 'gb-drawing-kit', 'venv', 'Scripts', 'python.exe'))
  out.push(join(home, '.dsh', 'skills', 'gb-drawing-kit', '.venv', 'Scripts', 'python.exe'))
  // venvs of a kit test folder (E:\GRAPH\nx_work\<test>\venv was the real setup)
  for (const root of (process.env.GB_DRAWING_KIT_VENV_ROOTS || '').split(';').concat(['E:\\GRAPH\\nx_work', 'D:\\dsh\\work\\nx'])) {
    if (!root || !existsSync(root)) continue
    try {
      for (const child of readdirSync(root).slice(0, 60)) {
        for (const sub of ['venv', '.venv']) {
          const probe = join(root, child, sub, 'Scripts', 'python.exe')
          if (existsSync(probe)) out.push(probe)
        }
      }
    } catch { /* a busy folder must not break detection */ }
  }
  for (const name of ['python', 'python3']) out.push(name)
  return out
}

function _hasOcp(exe) {
  return new Promise((resolvePromise) => {
    let done = false
    try {
      const child = spawn(exe, ['-c', 'import OCP'], { windowsHide: true, stdio: 'ignore' })
      const timer = setTimeout(() => { if (!done) { done = true; try { child.kill() } catch { /* */ } resolvePromise(false) } }, 15000)
      child.on('error', () => { if (!done) { done = true; clearTimeout(timer); resolvePromise(false) } })
      child.on('close', (code) => { if (!done) { done = true; clearTimeout(timer); resolvePromise(code === 0) } })
    } catch {
      if (!done) { done = true; resolvePromise(false) }
    }
  })
}

/** { installed, scripts, python, reason } — kit dir + a python that imports OCP. */
export async function detectKit() {
  if (_kitProbe.value && Date.now() - _kitProbe.at < 60000) return _kitProbe.value
  let scripts = null
  for (const root of _kitScriptsRoots()) {
    for (const probe of [root, join(root, 'scripts')]) {
      if (existsSync(join(probe, 'step_read_part.py'))) { scripts = probe; break }
    }
    if (scripts) break
  }
  let python = null
  if (scripts) {
    for (const exe of _kitPythonCandidates()) {
      if (!exe) continue
      if ((exe.includes('\\') || exe.includes('/')) && !existsSync(exe)) continue
      if (await _hasOcp(exe)) { python = exe; break }
    }
  }
  let reason = ''
  if (!scripts) reason = 'gb-drawing-kit not found (install the skill or set GB_DRAWING_KIT_HOME)'
  else if (!python) reason = 'no python with cadquery-ocp found (create a venv or set GB_DRAWING_KIT_PYTHON)'
  const value = { installed: Boolean(scripts && python), scripts, python, reason }
  _kitProbe = { at: Date.now(), value }
  return value
}

export function registerPanelRoutes({ webServer, bridge, outputDir }) {
  const lastActions = []

  const routes = []

  routes.push({
    kind: 'exact',
    path: '/dsh-nx/state',
    async handler(req, res) {
      const url = new URL(req.url ?? '/dsh-nx/state', 'http://localhost')
      const probe = url.searchParams.get('probe') === '1'
      let session = 0
      try {
        session = typeof bridge.normalizeSession === 'function'
          ? bridge.normalizeSession(url.searchParams.get('session') ?? 0)
          : 0
      } catch (error) {
        send(res, 400, { ok: false, error: String(error?.message ?? error) })
        return
      }
      const status = bridge.status(session)
      const sessions = typeof bridge.sessions === 'function'
        ? bridge.sessions().map((item) => ({
          session: item.session,
          running: item.running === true,
          pid: item.pid ?? null,
          release: item.release ?? null,
          root: item.root ?? null,
        }))
        : [{ session: 0, running: status.running === true, pid: status.pid ?? null, release: status.release ?? null, root: status.root ?? null }]
      let kitEngine
      try {
        kitEngine = await detectKit()
      } catch (error) {
        kitEngine = { installed: false, scripts: null, python: null, reason: String(error?.message ?? error) }
      }
      const payload = {
        session,
        maxSessions: bridge.maxSessions ?? 1,
        sessions,
        bridge: {
          running: status.running === true,
          pid: status.pid ?? null,
          root: status.root ?? null,
          nxHome: status.nxHome ?? null,
          commands: Array.isArray(status.commands) ? status.commands.length : 0,
        },
        engines: { kit: kitEngine, nx: { installed: true } },
        nx: null,
        probe: null,
        probeError: null,
        artefacts: await recentArtefacts(outputDir),
        outputDir,
        actions: lastActions.slice(0, 12),
      }
      if (probe && status.running) {
        try {
          const live = await bridge.request('status', {}, { timeoutMs: 30000, session })
          payload.probe = {
            release: live.release ?? null,
            fullRelease: live.fullRelease ?? null,
            isBatch: live.isBatch === true,
            uptimeSeconds: live.uptimeSeconds ?? null,
            displayParts: Array.isArray(live.displayParts) ? live.displayParts : [],
          }
        } catch (error) {
          payload.probeError = String(error?.message ?? error)
        }
      }
      send(res, 200, payload)
    },
  })

  routes.push({
    kind: 'exact',
    path: '/dsh-nx/action',
    async handler(req, res) {
      if (req.method !== 'POST') {
        send(res, 405, { ok: false, error: 'POST required' })
        return
      }
      let body
      try {
        body = await readBody(req)
      } catch (error) {
        send(res, 400, { ok: false, error: String(error?.message ?? error) })
        return
      }
      const command = String(body.command ?? '')
      let session = 0
      try {
        session = typeof bridge.normalizeSession === 'function' ? bridge.normalizeSession(body.session ?? 0) : 0
      } catch (error) {
        send(res, 400, { ok: false, error: String(error?.message ?? error) })
        return
      }
      if (!PANEL_COMMANDS.has(command)) {
        send(res, 400, { ok: false, error: `command "${command}" is not available from the panel` })
        return
      }
      const requested = body.args && typeof body.args === 'object' ? body.args : {}
      // Batch drafting opens and draws every component, so it needs room to breathe; anything
      // else keeps the old 4 minute ceiling. Cap at 30 minutes so a hung request cannot park a
      // connection for the rest of the session.
      const fallbackTimeout = command === 'batch_drawings' ? 900000 : 240000
      const requestedTimeout = Number(body.timeoutMs) > 0 ? Number(body.timeoutMs) : fallbackTimeout
      const timeoutMs = Math.min(Math.max(requestedTimeout, 15000), 1800000)
      const started = Date.now()
      const record = { command, at: started, ok: false, ms: 0, summary: '', file: null, session }

      // The panel's "打开零件" field names the part every button works on. Without this the
      // action silently hit whatever NX happened to display, which is how a PDF ended up
      // named after the wrong part.
      const targetPart = String(body.path ?? '').trim()
      let leafFromPath = ''
      if (targetPart && command !== 'open' && command !== 'new') {
        const resolved = await resolveRequested(targetPart)
        if (!resolved) {
          lastActions.unshift(Object.assign({}, record, {
            ms: 0, summary: `file not found: ${targetPart}`, at: started,
          }))
          lastActions.length = Math.min(lastActions.length, 20)
          send(res, 200, { ok: false, error: `file not found: ${targetPart}` })
          return
        }
        try {
          await bridge.request('open', { path: resolved }, { timeoutMs: 180000, session })
          if (requested.path === resolved || requested.path === targetPart) delete requested.path
        } catch (error) {
          const message = `cannot open ${resolved}: ${String(error?.message ?? error)}`
          lastActions.unshift(Object.assign({}, record, { ms: 0, summary: message }))
          lastActions.length = Math.min(lastActions.length, 20)
          send(res, 200, { ok: false, error: message })
          return
        }
        leafFromPath = basename(resolved, extname(resolved)).replace(/[\\/:*?"<>|]/g, '_')
      }
      let args
      try {
        args = await withDefaults(bridge, outputDir, command, requested, { leaf: leafFromPath, session })
      } catch (error) {
        send(res, 200, { ok: false, error: String(error?.message ?? error) })
        return
      }
      try {
        const result = await bridge.request(command, args, { timeoutMs, session })
        record.ok = true
        record.ms = Date.now() - started
        record.summary = summarise(command, result)
        record.file = artefactOf(command, result)
        lastActions.unshift(record)
        lastActions.length = Math.min(lastActions.length, 20)
        send(res, 200, { ok: true, result, ms: record.ms, summary: record.summary, file: record.file })
      } catch (error) {
        record.ms = Date.now() - started
        record.summary = String(error?.message ?? error)
        lastActions.unshift(record)
        lastActions.length = Math.min(lastActions.length, 20)
        send(res, 200, { ok: false, error: record.summary, ms: record.ms })
      }
    },
  })

  // A file link inside the conversation is a dsh-resource address rather than a Windows path:
  // dsh-resource://file/session/session-<id>/<path relative to the workspace>. Rebuild it against
  // every plausible workspace root (the plugin runs with the profile as its cwd, not the
  // workspace), and fall back to those roots for plain relative paths too.
  function workspaceRoots() {
    const roots = [process.cwd()]
    // outputDir is normally <workspace>/work/nx/out, so walk up from it as well.
    let current = resolve(outputDir)
    for (let step = 0; step < 4; step += 1) {
      current = resolve(current, '..')
      roots.push(current)
    }
    roots.push(resolve(outputDir))
    return roots.filter((item, index) => roots.indexOf(item) === index)
  }

  async function firstExisting(candidate) {
    try {
      if ((await stat(candidate)).isFile()) return candidate
    } catch {
      // not there
    }
    return ''
  }

  // Callers sometimes hand over a URL-escaped path: a Chinese file name arrives as
  // "...\enclosure\%E4%B8%8A%E5%A3%B3.prt" and no such file exists, which used to read as
  // "the part is gone" when the part was right there. Only unescape when the literal path is
  // missing and the decoded one is a real file, so a genuine "%" in a name keeps working.
  async function unescapePath(text) {
    if (!/%[0-9a-fA-F]{2}/.test(text)) return text
    if (await firstExisting(text)) return text
    let decoded
    try {
      decoded = decodeURIComponent(text)
    } catch {
      return text
    }
    if (decoded === text) return text
    const hit = await firstExisting(decoded)
    return hit || text
  }

  // Path of the part the NX session has on display, when its file name matches `leaf`. Used as a
  // fallback for callers that hand over a relative or otherwise stale path for a part that is
  // already open: previewing what the session actually has beats a "no such file" dead end.
  async function openPartNamed(leaf) {
    const wanted = String(leaf ?? '').trim().toLowerCase()
    if (!wanted) return ''
    try {
      const info = await bridge.request('info')
      const fullPath = String(info?.fullPath ?? '')
      if (fullPath && basename(fullPath).toLowerCase() === wanted) return fullPath
    } catch {
      // no session, nothing to adopt
    }
    return ''
  }

  async function resolveRequested(raw) {
    const text = await unescapePath(String(raw ?? '').trim())
    if (!text) return text
    const roots = workspaceRoots()

    if (/^dsh-resource:/i.test(text)) {
      const parts = text
        .replace(/^dsh-resource:\/*/i, '')
        .split(/[\\/]+/)
        .filter(Boolean)
      // ["file", "session", "session-<id>", ...relative segments]
      const tail = parts.slice(3)
      if (!tail.length) return text
      for (const root of roots) {
        const candidate = resolve(root, ...tail)
        const found = await firstExisting(candidate)
        if (found) return found
      }
      return resolve(roots[0], ...tail)
    }

    const direct = resolve(text)
    const hit = await firstExisting(direct)
    if (hit) return hit
    // An absolute path that is missing: report it as-is, the message is the useful part.
    if (/^[a-zA-Z]:[\\/]/.test(text) || text.startsWith('\\\\')) return direct
    const tail = text.split(/[\\/]+/).filter(Boolean)
    if (!tail.length) return direct
    for (const root of roots) {
      const candidate = resolve(root, ...tail)
      const found = await firstExisting(candidate)
      if (found) return found
    }
    return direct
  }

  routes.push({
    kind: 'exact',
    path: '/dsh-nx/session/stop',
    async handler(req, res) {
      if (req.method !== 'POST') {
        send(res, 405, { ok: false, error: 'POST required' })
        return
      }
      let body = {}
      try {
        body = await readBody(req)
      } catch {
        body = {}
      }
      let session
      if (body && body.session !== undefined && body.session !== null && body.session !== '') {
        try {
          session = typeof bridge.normalizeSession === 'function' ? bridge.normalizeSession(body.session) : 0
        } catch (error) {
          send(res, 400, { ok: false, error: String(error?.message ?? error) })
          return
        }
      }
      try {
        await bridge.stop('closed from the NX panel', session)
        send(res, 200, { ok: true, session: session ?? null })
      } catch (error) {
        send(res, 200, { ok: false, error: String(error?.message ?? error) })
      }
    },
  })

  routes.push({
    kind: 'exact',
    path: '/dsh-nx/pick',
    async handler(req, res) {
      try {
        const picked = await pickPartFile()
        send(res, 200, picked
          ? { ok: true, path: picked }
          : { ok: false, cancelled: true })
      } catch (error) {
        send(res, 200, { ok: false, error: String(error?.message ?? error) })
      }
    },
  })

  routes.push({
    kind: 'exact',
    path: '/dsh-nx/open',
    async handler(req, res) {
      if (req.method !== 'POST') {
        send(res, 405, { ok: false, error: 'POST required' })
        return
      }
      let body
      try {
        body = await readBody(req)
      } catch (error) {
        send(res, 400, { ok: false, error: String(error?.message ?? error) })
        return
      }
      const requested = String(body.path ?? '')
      if (!requested) {
        send(res, 400, { ok: false, error: 'path required' })
        return
      }
      let session = 0
      try {
        session = typeof bridge.normalizeSession === 'function' ? bridge.normalizeSession(body.session ?? 0) : 0
      } catch (error) {
        send(res, 400, { ok: false, error: String(error?.message ?? error) })
        return
      }
      // 预览改成实时渲染了：这里只让 NX 把这个文件变成当前工作部件，
      // 面板随后的 iframe 指向 /dsh-nx/live3d/，直接显示它的实时网格。
      try {
        const sourcePath = await resolveRequested(requested)
        await bridge.request('open', { path: sourcePath }, { timeoutMs: 180000, session })
        send(res, 200, { ok: true, path: sourcePath, session })
      } catch (error) {
        send(res, 200, { ok: false, error: String(error?.message ?? error) })
      }
    },
  })

  routes.push({
    kind: 'exact',
    path: '/dsh-nx/reveal',
    async handler(req, res) {
      if (req.method !== 'POST') {
        send(res, 405, { ok: false, error: 'POST required' })
        return
      }
      let body
      try {
        body = await readBody(req)
      } catch (error) {
        send(res, 400, { ok: false, error: String(error?.message ?? error) })
        return
      }
      const target = resolve(await unescapePath(String(body.path ?? '')))
      if (!target) {
        send(res, 400, { ok: false, error: 'path required' })
        return
      }
      let info
      try {
        info = await stat(target)
      } catch {
        send(res, 404, { ok: false, error: `no such file: ${target}` })
        return
      }
      try {
        // explorer /select,<file> opens the containing folder with the file highlighted.
        const child = info.isDirectory()
          ? spawn('explorer.exe', [target], { detached: true, stdio: 'ignore' })
          : spawn('explorer.exe', [`/select,${target}`], { detached: true, stdio: 'ignore' })
        child.unref()
        send(res, 200, { ok: true, path: target, folder: dirname(target) })
      } catch (error) {
        send(res, 200, { ok: false, error: String(error?.message ?? error), path: target })
      }
    },
  })


  const disposers = routes.map((route) => webServer.register({
    ...route,
    // Every panel route goes through the same-origin gate: see sameOrigin() above.
    handler(req, res) {
      if (!sameOrigin(req)) {
        send(res, 403, { ok: false, error: 'cross-origin request refused' })
        return undefined
      }
      return route.handler(req, res)
    },
  }))
  return () => {
    for (const dispose of disposers) {
      if (typeof dispose === 'function') dispose()
    }
  }
}

/** Export formats and the extension each one wants. */
const EXTENSION = { step: 'stp', iges: 'igs', stl: 'stl' }

/**
 * Fill in the output paths a panel button cannot ask the user for.
 *
 * The panel's one-click buttons name a command, not a destination, so the
 * artefact lands under `<outputDir>/panel/<current part>` and shows up in the
 * panel's own list afterwards. Nothing is invented when the caller did pass a
 * path: tool calls stay authoritative.
 */
async function withDefaults(bridge, outputDir, command, args, options) {
  const next = { ...args }
  const wantsPath = (command === 'export' && !next.path)
    || (command === 'pdf' && !next.path)
    || (command === 'asm_bom' && !next.csv)
    || (command === 'asm_list' && !next.csv)
    || (command === 'bom_table' && !next.csv)
    || (command === 'batch_drawings' && !next.outDir)
  if (!wantsPath) return next

  // The part the user typed into "打开零件" wins over whatever NX displays: outputs must
  // be named after the part the panel is pointed at.
  let leaf = options && options.leaf ? options.leaf : ''
  if (!leaf) {
    try {
      const info = await bridge.request('info', {}, { timeoutMs: 60000, session: options && options.session !== undefined ? options.session : 0 })
      if (info && typeof info.leaf === 'string' && info.leaf) {
        leaf = info.leaf.replace(/[\\/:*?"<>|]/g, '_')
      }
    } catch {
      // no part open yet: the bridge will answer with its own error
    }
  }
  if (!leaf) leaf = 'part'

  const folder = join(outputDir, 'panel')
  if (command === 'export') {
    next.format = String(next.format ?? 'step').toLowerCase()
    const extension = EXTENSION[next.format] ?? next.format
    next.path = join(folder, `${leaf}.${extension}`)
    // Repeated clicks must overwrite the previous export instead of failing on it.
    if (next.overwrite === undefined) next.overwrite = true
  } else if (command === 'pdf') {
    next.path = join(folder, `${leaf}.pdf`)
    if (next.overwrite === undefined) next.overwrite = true
  } else if (command === 'bom_table') {
    next.csv = join(folder, `${leaf}_bom.csv`)
  } else if (command === 'asm_list') {
    next.csv = join(folder, `${leaf}_components.csv`)
  } else if (command === 'batch_drawings') {
    // One folder per run so a second batch never overwrites the first.
    next.outDir = join(folder, 'batch', `${leaf}-${stamp()}`)
  } else {
    next.csv = join(folder, `${leaf}_bom.csv`)
    if (next.overwrite === undefined) next.overwrite = true
  }
  await mkdir(dirname(next.path ?? next.csv ?? next.outDir), { recursive: true })
  return next
}

/** yyyyMMdd-HHmmss, for folders a run should not reuse. */
function stamp() {
  const now = new Date()
  const pad = (value) => String(value).padStart(2, '0')
  return `${now.getFullYear()}${pad(now.getMonth() + 1)}${pad(now.getDate())}`
    + `-${pad(now.getHours())}${pad(now.getMinutes())}${pad(now.getSeconds())}`
}

/** One line the panel can show after an action, without shipping the payload. */
function summarise(command, result) {
  if (!result || typeof result !== 'object') return String(result ?? '')
  switch (command) {
    case 'open':
    case 'save':
      return `${command} ${result.leaf ?? ''} ${result.fullPath ?? ''}`.trim()
    case 'info': {
      const bodies = Array.isArray(result.bodies) ? result.bodies.length : Number(result.bodies ?? 0)
      const sheets = Array.isArray(result.sheets) ? result.sheets.length : 0
      const what = bodies > 0 ? `${bodies} body/bodies` : 'no body (assembly)'
      return `part ${result.leaf ?? ''}, ${what}, ${sheets} sheet(s)`
    }
    case 'measure':
      return result.assembly === true
        ? `assembly, ${result.components ?? 0} component(s)`
        : `volume ${round(result.volume)} mm³, mass ${round(result.mass)} kg`
    case 'export':
      return `${result.format ?? 'export'} ${result.exists ? 'written' : 'missing'} ${result.bytes ?? 0} bytes`
    case 'drawing': {
      const name = result.sheet?.name ?? result.sheet ?? ''
      const views = Array.isArray(result.views) ? result.views.length : 0
      return `sheet ${name}${result.reused ? ' (reused)' : ''}, ${views} view(s)`
    }
    case 'pdf':
      return `pdf ${result.exists ? 'written' : 'missing'} ${result.bytes ?? 0} bytes`
    case 'asm_bom':
      return `bom ${result.totals?.distinct ?? 0} distinct part(s)`
    case 'asm_clearance':
      return `clearance ${round(result.minimum)} mm over ${result.checked ?? 0} component(s)`
    case 'asm_list':
      return `assembly ${result.componentCount ?? 0} component(s)`
    case 'layers':
      return `layers: ${Array.isArray(result.layers) ? result.layers.length : 'ok'}`
    case 'refset':
      return `reference sets: ${Array.isArray(result.referenceSets) ? result.referenceSets.length : 'ok'}`
    case 'bom_table':
      return `table ${result.rows ?? 0} row(s), ${result.quantity ?? 0} part(s), ${round(result.mass)} kg`
    case 'batch_drawings':
      return `batch ${result.drawn ?? 0}/${result.parts ?? 0} drawing(s) printed` +
        ` · ${result.files?.length ?? result.drawn ?? 0} pdf` +
        ` · ${result.models?.length ?? 0} prt`
    case 'section_view':
      return `section ${result.view?.name ?? ''} of ${result.parent ?? ''} (${result.type ?? ''})`
    case 'note':
      return `note ${result.lines ?? 0} line(s) at ${Array.isArray(result.at) ? result.at.join(',') : ''}`
    case 'explode': {
      const restoring = result.restored !== undefined
      const count = restoring
        ? result.restored
        : (result.exploded ?? (Array.isArray(result.moves) ? result.moves.length : 0))
      const where = result.distance ? ` by ${result.distance} mm` : ''
      return `${restoring ? 'restored' : 'exploded'} ${count} component(s)${restoring ? '' : where}`
    }
    case 'faces':
      return `${Array.isArray(result.faces) ? result.faces.length : 0} face(s)`
    case 'annotate':
      return `${result.notes ?? 0} note(s)`
    default:
      return command
  }
}

/**
 * The file (or folder) an action just produced, so the panel can offer it as a chip instead of
 * asking the user to guess where the artefact went. `null` for actions that write nothing.
 */
function artefactOf(command, result) {
  if (!result || typeof result !== 'object') return null
  const file = (path, note) => (path ? { path, note: note ?? '' } : null)
  switch (command) {
    case 'export':
      return file(result.path, result.exists ? `${result.bytes ?? 0} B` : '未写出')
    case 'pdf':
      return file(result.path, result.exists ? `${result.bytes ?? 0} B` : '未写出')
    case 'save':
      return file(result.fullPath, result.bytes ? `${result.bytes} B` : '已保存')
    case 'asm_bom':
      return file(result.csv, `${result.csvBytes ?? result.bytes ?? 0} B`)
    case 'bom_table':
      // The merged button draws the table and writes the CSV in the same call.
      return file(result.csv, result.csvBytes ? `${result.csvBytes} B` : '仅表格')
    case 'asm_list':
      return file(result.csv, result.csvBytes ? `${result.csvBytes} B` : '清单')
    case 'batch_drawings':
      return file(result.outDir, `${result.drawn ?? 0}/${result.parts ?? 0} 份` +
        ` · ${result.files?.length ?? result.drawn ?? 0} pdf · ${result.models?.length ?? 0} prt`)
    default:
      return null
  }
}

function round(value) {
  const number = Number(value)
  if (!Number.isFinite(number)) return '?'
  return Math.abs(number) >= 100 ? number.toFixed(0) : number.toFixed(3)
}

/** Triangle count from a binary STL header (84 bytes in) so the panel can label the mesh. */
