/**
 * Client for the resident NXOpen worker (`python/nxworker.py`).
 *
 * NX is expensive to start (a full `run_journal.exe` launch costs ~25 s), so
 * the worker runs once and is driven through two directories of JSON files:
 * the client drops `req/<id>.json`, the worker answers `resp/<id>.json`.
 * Requests are serialised — one NX session cannot serve two journals at once.
 */
import { spawn } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { randomUUID } from 'node:crypto';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const DEFAULT_WORKER = path.join(HERE, '..', 'python', 'nxworker.py');

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

/** Kill a process and its children; NX spawns a small tree. */
const IS_WINDOWS = process.platform === 'win32';

/** Why this plugin cannot work here — used by ensure() and by the tool layer. */
const PLATFORM_HINT = 'dsh-nx drives Siemens NX through its batch runner '
    + '(NXBIN\\run_journal.exe) and kills the worker tree with taskkill — both are Windows-only. '
    + 'This host is ' + process.platform + '.';

async function killTree(pid) {
    if (pid === undefined || pid === null || !IS_WINDOWS)
        return;
    await new Promise((resolve) => {
        const child = spawn('taskkill', ['/pid', String(pid), '/T', '/F'], { windowsHide: true, stdio: 'ignore' });
        child.on('exit', () => resolve());
        child.on('error', () => resolve());
    });
}

/** Places NX gets installed: the Siemens folders first, then the usual app drives. */
const NX_INSTALL_ROOTS = [
    'C:\\Program Files\\Siemens',
    'C:\\Program Files\\Siemens PLM Software',
    'C:\\Program Files (x86)\\Siemens',
    'C:\\Siemens',
    'C:\\software',
    'C:\\apps',
    'D:\\Program Files\\Siemens',
    'D:\\Program Files\\Siemens PLM Software',
    'D:\\Siemens',
    'D:\\software',
    'D:\\apps',
];

/** Does `dir` look like an NX install root, i.e. does it hold NXBIN\run_journal.exe? */
function isNxHome(dir) {
    try {
        return fs.existsSync(path.join(dir, 'NXBIN', 'run_journal.exe'));
    }
    catch {
        // an unreadable drive is simply not an install
        return false;
    }
}

/** Folders that never hold an NX install; skipping them keeps the probe fast. */
const SKIP_DIRS = new Set([
    'windows', 'users', 'programdata', '$recycle.bin', 'system volume information',
    'recovery', 'perflogs', 'msocache', 'config.msi', 'node_modules', '.git',
]);

/** Immediate sub folders of `dir`, without the ones no install lives in. */
function subDirs(dir) {
    try {
        return fs.readdirSync(dir, { withFileTypes: true })
            .filter((entry) => entry.isDirectory() && !SKIP_DIRS.has(entry.name.toLowerCase()))
            .map((entry) => path.join(dir, entry.name));
    }
    catch {
        return [];
    }
}

/**
 * NX install root: UGII_BASE_DIR when it really is one, else the usual Siemens
 * folders (and their sub folders), then the top level of every existing drive --
 * so a machine that keeps NX on E:\ or in D:\apps\Siemens\NX is found without
 * needing any environment variable.
 */
function findNxHome() {
    const env = process.env.UGII_BASE_DIR;
    if (env && isNxHome(env))
        return env;
    const seen = new Set();
    const hit = (dir) => {
        const key = String(dir).toLowerCase();
        if (!key || seen.has(key))
            return false;
        seen.add(key);
        return isNxHome(dir);
    };
    for (const base of NX_INSTALL_ROOTS) {
        if (hit(base))
            return base;
        const first = subDirs(base);
        for (const sub of first) {
            if (hit(sub))
                return sub;
        }
        for (const sub of first) {
            for (const deep of subDirs(sub)) {
                if (hit(deep))
                    return deep;
            }
        }
    }
    for (let code = 65; code <= 90; code += 1) {
        const drive = `${String.fromCharCode(code)}:\\`;
        let exists = false;
        try {
            exists = fs.existsSync(drive);
        }
        catch {
            exists = false;
        }
        if (!exists)
            continue;
        if (hit(drive))
            return drive;
        for (const sub of subDirs(drive)) {
            if (hit(sub))
                return sub;
        }
    }
    return 'C:\\Program Files\\Siemens\\NX';
}

export class NxBridge {
    constructor(config = {}) {
        this.root = config.root ?? path.join(os.homedir(), '.dsh-nx', 'bridge');
        this.nxHome = config.nxHome ?? findNxHome();
        this.outputDir = config.outputDir ?? path.join(os.homedir(), '.dsh-nx', 'out');
        this.worker = config.worker ?? DEFAULT_WORKER;
        this.startTimeoutMs = config.startTimeoutMs ?? 240_000;
        this.requestTimeoutMs = config.requestTimeoutMs ?? 180_000;
        this.reqDir = path.join(this.root, 'req');
        this.respDir = path.join(this.root, 'resp');
        this.readyPath = path.join(this.root, 'ready.json');
        this.logPath = path.join(this.root, 'bridge.log');
        this.child = undefined;
        this.pid = undefined;
        this.queue = Promise.resolve();
        this.starting = undefined;
    }

    get runJournal() {
        return path.join(this.nxHome, 'NXBIN', 'run_journal.exe');
    }

    prepare() {
        for (const dir of [this.root, this.reqDir, this.respDir]) {
            fs.mkdirSync(dir, { recursive: true });
        }
    }

    /** Read the ready file of a live worker, or undefined. */
    readReady() {
        try {
            const ready = JSON.parse(fs.readFileSync(this.readyPath, 'utf8'));
            if (ready?.stopping === true)
                return undefined;
            if (ready?.pid !== undefined && !isAlive(ready.pid))
                return undefined;
            return ready;
        }
        catch {
            return undefined;
        }
    }

    /** Start the worker if it is not already answering. Idempotent. */
    async ensure() {
        /* 与其让用户看到 "ENOENT: run_journal.exe" 或 "spawn taskkill ENOENT"，
           不如在真正要拉起 NX 之前把原因说清楚。 */
        if (!IS_WINDOWS)
            throw new Error(PLATFORM_HINT);
        const ready = this.readReady();
        if (ready !== undefined) {
            this.pid = ready.pid;
            return ready;
        }
        if (this.starting !== undefined)
            return this.starting;
        this.starting = this.start().finally(() => {
            this.starting = undefined;
        });
        return this.starting;
    }

    async start() {
        this.prepare();
        if (!fs.existsSync(this.runJournal)) {
            throw new Error(`NX journal runner not found: ${this.runJournal} — set the nxHome option or UGII_BASE_DIR`);
        }
        if (!fs.existsSync(this.worker)) {
            throw new Error(`NX worker script missing: ${this.worker}`);
        }
        // Stale files from a crashed run would be answered instead of ours.
        for (const stale of [this.readyPath, path.join(this.root, 'fatal.log')]) {
            try {
                fs.rmSync(stale, { force: true });
            }
            catch { /* ignore */ }
        }
        for (const name of safeReaddir(this.reqDir))
            fs.rmSync(path.join(this.reqDir, name), { force: true });
        for (const name of safeReaddir(this.respDir))
            fs.rmSync(path.join(this.respDir, name), { force: true });

        const child = spawn(this.runJournal, [this.worker], {
            cwd: path.dirname(this.worker),
            env: { ...process.env, NXBRIDGE_ROOT: this.root, NXBRIDGE_OUT: this.outputDir },
            windowsHide: true,
            stdio: 'ignore',
            // NX takes ~25 s to start and keeps a modelling session in memory:
            // detach it so it outlives this client and the next call reuses it.
            detached: true,
        });
        this.child = child;
        child.on('error', () => { /* surfaced through the ready timeout */ });
        child.unref();

        const deadline = Date.now() + this.startTimeoutMs;
        let wait = 50;
        while (Date.now() < deadline) {
            const ready = this.readReady();
            if (ready !== undefined) {
                this.pid = ready.pid;
                return ready;
            }
            if (child.exitCode !== null && child.exitCode !== undefined)
                break;
            // NX needs ~25 s to come up; polling every 6 ms for that long is pure waste.
            await sleep(wait);
            wait = Math.min(500, Math.round(wait * 1.2));
        }
        const fatal = this.readTail(path.join(this.root, 'fatal.log'));
        throw new Error(`NX worker did not become ready within ${Math.round(this.startTimeoutMs / 1000)} s`
            + (fatal === '' ? '' : `\n${fatal}`));
    }

    readTail(file, limit = 4000) {
        try {
            const text = fs.readFileSync(file, 'utf8');
            return text.length > limit ? text.slice(-limit) : text;
        }
        catch {
            return '';
        }
    }

    /** Send one command and resolve with its result (throws on worker error). */
    request(cmd, args = {}, options = {}) {
        const run = () => this.dispatch(cmd, args, options);
        const queued = this.queue.then(run, run);
        this.queue = queued.then(() => undefined, () => undefined);
        return queued;
    }

    async dispatch(cmd, args, options) {
        const timeoutMs = options.timeoutMs ?? this.requestTimeoutMs;
        await this.ensure();
        const id = options.id ?? randomUUID().replaceAll('-', '').slice(0, 8);
        const reqPath = path.join(this.reqDir, `${id}.json`);
        const respPath = path.join(this.respDir, `${id}.json`);
        fs.writeFileSync(reqPath, JSON.stringify({ id, cmd, args }), 'utf8');
        const deadline = Date.now() + timeoutMs;
        let wait = 4;
        while (Date.now() < deadline) {
            if (fs.existsSync(respPath)) {
                const text = fs.readFileSync(respPath, 'utf8');
                fs.rmSync(respPath, { force: true });
                const resp = JSON.parse(text);
                if (resp.ok !== true) {
                    const error = new Error(resp.error ?? 'NX command failed');
                    error.command = cmd;
                    error.trace = resp.trace;
                    throw error;
                }
                return resp.result;
            }
            await sleep(wait);
            // A modelling call takes tens of seconds: poll fast enough to feel instant for
            // short commands, then back off so a 90 s export does not cost 15 000 stats.
            wait = Math.min(120, Math.round(wait * 1.35));
        }
        fs.rmSync(reqPath, { force: true });
        // A hung command blocks the whole session: drop NX so the next call restarts.
        await this.stop(`timeout after ${timeoutMs} ms on ${cmd}`);
        throw new Error(`NX command "${cmd}" timed out after ${Math.round(timeoutMs / 1000)} s; the NX session was stopped`);
    }

    /** Ask the worker to exit, then make sure the process is gone. */
    async stop(reason = 'requested') {
        const pid = this.pid ?? this.readReady()?.pid;
        const marker = `${randomUUID().replaceAll('-', '').slice(0, 8)}`;
        const respPath = path.join(this.respDir, `${marker}.json`);
        if (pid !== undefined) {
            try {
                fs.writeFileSync(path.join(this.reqDir, `${marker}.json`),
                    JSON.stringify({ id: marker, cmd: 'quit', args: { reason } }), 'utf8');
            }
            catch { /* ignore */ }
        }
        /* The worker is in the middle of nothing most of the time, but a stop can land
           while a 90 s export is running: give it a real grace period and watch the ready
           file disappear, instead of killing the tree after a flat 300 ms and losing the
           translator's output. */
        const deadline = Date.now() + 5000;
        while (pid !== undefined && Date.now() < deadline) {
            if (respPath !== undefined && fs.existsSync(respPath))
                break;
            if (!isAlive(pid))
                break;
            await sleep(100);
        }
        if (pid !== undefined && isAlive(pid))
            await killTree(pid);
        try {
            fs.rmSync(respPath, { force: true });
        }
        catch { /* ignore */ }
        this.child = undefined;
        this.pid = undefined;
        try {
            fs.rmSync(this.readyPath, { force: true });
        }
        catch { /* ignore */ }
    }

    /** Stop and start again (recovers from a crashed or wedged session). */
    async restart() {
        await this.stop('restart');
        return this.start();
    }

    status() {
        const ready = this.readReady();
        return {
            root: this.root,
            nxHome: this.nxHome,
            worker: this.worker,
            running: ready !== undefined,
            ...(ready === undefined ? {} : { pid: ready.pid, release: ready.release, commands: ready.commands }),
        };
    }
}

function isAlive(pid) {
    if (pid === undefined || pid === null)
        return false;
    try {
        process.kill(pid, 0);
        return true;
    }
    catch {
    return false;
    }
}

/**
 * Pool of independent NX worker sessions.
 *
 * Session 0 is the original single bridge (`root`, `outputDir`); session i >= 1 runs its own
 * NX process with `<root>-s<i>` as its bridge directory and `<outputDir>/session-<i>` as its
 * default output folder. Every session has its own work part and loaded parts; requests to
 * different sessions run in parallel, requests to one session queue like before. The pool is
 * hard-capped at 16 sessions (the measured ceiling for a 16-thread machine).
 */
export class NxPool {
    constructor(config = {}) {
        this.maxSessions = Math.max(1, Math.min(16, Number.parseInt(config.maxSessions ?? 16, 10) || 16));
        this.baseRoot = config.root ?? path.join(os.homedir(), '.dsh-nx', 'bridge');
        this.outputDir = config.outputDir ?? path.join(os.homedir(), '.dsh-nx', 'out');
        this.config = config;
        this.bridges = new Map();
    }

    /** Turn a session argument into 0..maxSessions-1 (default 0), refuse anything else. */
    normalizeSession(session) {
        const n = session === undefined || session === null || session === '' ? 0 : Number(session);
        if (!Number.isInteger(n) || n < 0 || n >= this.maxSessions) {
            throw new Error(`NX session must be an integer 0..${this.maxSessions - 1}`
                + ` (got ${String(session)}); the pool allows at most ${this.maxSessions} concurrent sessions`);
        }
        return n;
    }

    bridgeFor(session = 0) {
        const n = this.normalizeSession(session);
        let bridge = this.bridges.get(n);
        if (bridge === undefined) {
            bridge = new NxBridge({
                ...this.config,
                root: n === 0 ? this.baseRoot : `${this.baseRoot}-s${n}`,
                outputDir: n === 0 ? this.outputDir : path.join(this.outputDir, `session-${n}`),
            });
            this.bridges.set(n, bridge);
        }
        return bridge;
    }

    get root() {
        return this.baseRoot;
    }

    async ensure(session = 0) {
        return this.bridgeFor(session).ensure();
    }

    request(cmd, args = {}, options = {}) {
        return this.bridgeFor(options.session).request(cmd, args, options);
    }

    status(session = 0) {
        return this.bridgeFor(session).status();
    }

    /** Stop one session (session given) or every live session (session undefined). */
    async stop(reason = 'requested', session) {
        if (session !== undefined && session !== null) {
            return this.bridgeFor(session).stop(reason);
        }
        const results = [];
        for (const [n, bridge] of this.bridges) {
            try {
                await bridge.stop(reason);
                results.push({ session: n, stopped: true });
            }
            catch (error) {
                results.push({ session: n, stopped: false, error: String(error?.message ?? error) });
            }
        }
        return results;
    }

    async restart(session = 0) {
        return this.bridgeFor(session).restart();
    }

    /** Status of every session slot (cheap: reads each session's ready.json). */
    sessions() {
        const list = [];
        for (let n = 0; n < this.maxSessions; n += 1) {
            try {
                const bridge = this.bridgeFor(n);
                const state = bridge.status();
                list.push({
                    session: n,
                    running: state.running === true,
                    pid: state.pid ?? null,
                    release: state.release ?? null,
                    root: state.root,
                });
            }
            catch (error) {
                list.push({ session: n, running: false, pid: null, error: String(error?.message ?? error) });
            }
        }
        return list;
    }
}

function safeReaddir(dir) {
    try {
        return fs.readdirSync(dir);
    }
    catch {
        return [];
    }
}
