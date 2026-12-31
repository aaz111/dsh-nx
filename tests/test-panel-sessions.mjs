/**
 * 面板路由的多会话行为：/dsh-nx/state?session=N、/dsh-nx/action 的 session、/dsh-nx/session/stop 按 session 关闭、/dsh-nx/open 的 session。
 * 运行：node test-panel-sessions.mjs
 */
import { registerPanelRoutes } from '../dsh-nx/lib/panel.js'
import { tmpdir } from 'node:os'
import { fileURLToPath } from 'node:url'

const routes = new Map()
const webServer = {
    register(route) {
        routes.set(route.path, route)
        return () => routes.delete(route.path)
    },
}

let requestCalls = []
let stopCalls = []
const bridge = {
    maxSessions: 16,
    normalizeSession(value) {
        const n = value === undefined || value === null || value === '' ? 0 : Number(value)
        if (!Number.isInteger(n) || n < 0 || n >= 16) throw new Error(`NX session must be an integer 0..15 (got ${String(value)})`)
        return n
    },
    status(session = 0) {
        return {
            root: `R${session}`, nxHome: 'NXHOME', worker: 'worker.py',
            running: session === 1, pid: session === 1 ? 222 : null,
            release: session === 1 ? '2512' : null, commands: session === 1 ? ['a', 'b'] : undefined,
        }
    },
    sessions() {
        return [
            { session: 0, running: false, pid: null, release: null, root: 'R0' },
            { session: 1, running: true, pid: 222, release: '2512', root: 'R1' },
        ]
    },
    async request(cmd, args, options = {}) {
        requestCalls.push({ cmd, args, session: options.session, timeoutMs: options.timeoutMs })
        if (cmd === 'status') return { release: '2512', isBatch: true, uptimeSeconds: 1, displayParts: ['p'] }
        if (cmd === 'info') return { leaf: 'p', fullPath: 'C:/p.prt' }
        return { leaf: 'p', ok: true }
    },
    async stop(reason, session) { stopCalls.push({ reason, session }) },
    async ensure() {},
}

registerPanelRoutes({ webServer, bridge, outputDir: tmpdir() })

async function call(path, { method = 'GET', url = path, body = null } = {}) {
    const route = routes.get(path) || [...routes.values()].find((r) => r.path === path)
    const req = {
        method, url,
        headers: { host: '127.0.0.1:1' },
        async *[Symbol.asyncIterator]() { if (body !== null) yield Buffer.from(JSON.stringify(body)) },
    }
    let text = ''
    let statusCode = 200
    const res = {
        set statusCode(v) { statusCode = v }, get statusCode() { return statusCode },
        setHeader() {}, end(chunk) { text += chunk == null ? '' : String(chunk) },
    }
    await route.handler(req, res)
    return { statusCode, json: text ? JSON.parse(text) : null }
}

const failures = []
const check = (cond, msg) => { console.log((cond ? '  PASS  ' : '  FAIL  ') + msg); if (!cond) failures.push(msg) }

// 1. default state → session 0
let r = await call('/dsh-nx/state')
check(r.json.session === 0 && r.json.maxSessions === 16, 'state 默认 session 0、maxSessions 16')
check(r.json.sessions.length === 2 && r.json.sessions[1].running === true && r.json.sessions[1].pid === 222, 'state.sessions 带各会话 running/pid')
check(r.json.bridge.root === 'R0' && r.json.bridge.running === false, 'state.bridge 是选中会话（0）的状态')

// 2. session=1&probe=1 → probe 的 bridge.request 带 session 1
requestCalls = []
r = await call('/dsh-nx/state', { url: '/dsh-nx/state?session=1&probe=1' })
const probeCall = requestCalls.find((c) => c.cmd === 'status')
check(r.json.session === 1 && r.json.bridge.root === 'R1', 'state?session=1 选中会话 1')
check(probeCall && probeCall.session === 1, 'probe 的 status 请求带到 session 1')
check(r.json.probe && r.json.probe.displayParts[0] === 'p', 'probe 回填到选中会话')

// 3. session=16 → 400 错误
r = await call('/dsh-nx/state', { url: '/dsh-nx/state?session=16' })
check(r.statusCode === 400 && r.json.ok === false && /0\.\.15/.test(r.json.error), 'state?session=16 → 400 拒绝')

// 4. action 带 session
requestCalls = []
r = await call('/dsh-nx/action', { method: 'POST', body: { command: 'info', session: 2 } })
check(r.json.ok === true, 'action info 成功')
check(requestCalls.length === 1 && requestCalls[0].cmd === 'info' && requestCalls[0].session === 2, 'action 的 info 请求带 session 2')

// 5. stop 按 session
stopCalls = []
r = await call('/dsh-nx/session/stop', { method: 'POST', body: { session: 3 } })
check(r.json.ok === true && stopCalls.length === 1 && stopCalls[0].session === 3, 'session/stop 停指定的 session 3')
stopCalls = []
r = await call('/dsh-nx/session/stop', { method: 'POST' })
check(r.json.ok === true && stopCalls.length === 1 && stopCalls[0].session === undefined, 'session/stop 无 body → 停全部（兼容旧行为）')

// 6. open 带 session
requestCalls = []
const readme = fileURLToPath(new URL('../dsh-nx/README.md', import.meta.url))
r = await call('/dsh-nx/open', { method: 'POST', body: { path: readme, session: 3 } })
check(r.json.ok === true, 'open 成功')
const openCall = requestCalls.find((c) => c.cmd === 'open')
check(openCall && openCall.session === 3, 'open 请求带 session 3')

console.log()
if (failures.length) { console.log('失败 ' + failures.length + ' 项'); process.exit(1) }
console.log('全部通过')
process.exit(0)
