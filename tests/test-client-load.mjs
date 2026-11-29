/**
 * 模拟 DSH 客户端模块系统的加载流程，验证 bundle 能被正确注册。
 *
 * 这一步比 test-client-id.mjs 更进一步：不只是比对字符串，而是真的
 * 在 vm 里执行 client.js 的 __ModuleLoader__.load 调用，抓 registration，
 * 再按宿主 register() 的口径算 key，然后按 arrive() 的口径去查。
 *
 * 运行：node tests/test-client-load.mjs
 */

import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import vm from 'node:vm';

const HERE = dirname(fileURLToPath(import.meta.url));
const ROOT = dirname(HERE);

// ---- 宿主侧的两段逻辑（从 app.asar 的 dsh-client-modules/lib/client.js 抄来的语义）----

function stripClientSuffix(spec) {
    return spec.endsWith('/client') ? spec.slice(0, -7) : spec;
}

/** register(registration) 存进 factories 的 key。 */
function factoryKeyOf(registration) {
    const ownerId = stripClientSuffix(registration.id);
    if (registration.chunk === undefined)
        return ownerId;
    return `${ownerId}#${registration.chunk}`;
}

// ---- 模拟 __ModuleLoader__ ----

const registrations = [];
const moduleLoader = {
    load(registration) {
        registrations.push(registration);
    },
    create() {
        return { load: (registration) => registrations.push(registration) };
    },
};

// ---- 执行 client.js ----

const clientPath = join(ROOT, 'dsh-nx', 'client.js');
const source = readFileSync(clientPath, 'utf8');

const sandbox = {
    window: { __ModuleLoader__: moduleLoader },
    // client.js 顶层只做注册，factory 内部才用到这些；不执行 factory 所以给空壳即可
    document: undefined,
    console,
    setTimeout,
    clearTimeout,
};
sandbox.globalThis = sandbox;

try {
    vm.createContext(sandbox);
    vm.runInContext(source, sandbox, { filename: clientPath });
}
catch (error) {
    console.error(`FAIL  执行 client.js 抛异常: ${error.message}`);
    process.exit(1);
}

// ---- 断言 ----

const results = [];
function check(name, condition, detail) {
    results.push({ name, ok: Boolean(condition), detail });
}

check('执行 client.js 产生 1 条 registration', registrations.length === 1,
    `实际 ${registrations.length} 条`);

if (registrations.length !== 1) {
    for (const r of results)
        console.log(`${r.ok ? 'ok  ' : 'FAIL'}  ${r.name}  (${r.detail})`);
    process.exit(1);
}

const registration = registrations[0];
const factoryKey = factoryKeyOf(registration);

// 宿主 arrive(row) 里的 row.id：来自 package.json 的 name
const pkg = JSON.parse(readFileSync(join(ROOT, 'package.json'), 'utf8'));
const rowId = pkg.name;

check('registration 有 factory 函数', typeof registration.factory === 'function',
    `type = ${typeof registration.factory}`);

check('factory 能注册进 factories', factoryKey === rowId,
    `factoryKey = ${JSON.stringify(factoryKey)}, row.id = ${JSON.stringify(rowId)}`);

// arrive() 的核心判断：factories.has(id)
const factories = new Map([[factoryKey, { factory: registration.factory }]]);
check('arrive(row) 能找到 factory', factories.has(rowId),
    `factories.has(${JSON.stringify(rowId)}) = ${factories.has(rowId)}`);

// 模拟 row 结构，走一遍 arrive 的判定分支
const row = { id: rowId, initialUrl: `/${rowId}/client.js` };
const arrived = factories.has(row.id) ? 'registered' : 'not-registered';
check('arrive 判定为 registered', arrived === 'registered',
    `判定结果 = ${arrived}`);

// ---- 输出 ----

for (const r of results)
    console.log(`${r.ok ? 'ok  ' : 'FAIL'}  ${r.name}  (${r.detail})`);

const failed = results.filter((r) => !r.ok);
if (failed.length > 0) {
    console.error(`\n${failed.length}/${results.length} 条断言失败`);
    console.error(`arrive() 会报: loaded without registering "${rowId}" via __ModuleLoader__.load`);
    process.exit(1);
}
console.log(`\n全部 ${results.length} 条断言通过 — bundle 能被宿主正确注册`);
