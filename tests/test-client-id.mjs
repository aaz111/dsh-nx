/**
 * 回归测试：客户端 bundle 自报的模块 id 必须等于 package.json 的 name。
 *
 * 为什么需要这个测试
 * ------------------
 * DSH 的 @deepseek-ai/dsh-client-modules 用**包名**作为 boot graph 的条目 id：
 *
 *   locatePkgJson()  读 package.json 的 name      -> packageName
 *   graphRow(packageName, ...)                    -> entry.id
 *   arrive(row)      拿 row.id 去 factories.has()  -> 找不到就判失败
 *   register(reg)    把 key 设为 stripClientSuffix(reg.id)
 *
 * 所以 bundle 自报的 id 写成裸名（'dsh-nx'）而包名是 scoped 的
 * （'@aaz111/dsh-nx'）时，两者对不上，arrive() 报
 * `loaded without registering "<包名>"`，**整个 factory 不执行**。
 *
 * 症状是「宿主侧全正常、客户端一件都不出现」，从工具能否使用完全看不出来，
 * 排查成本很高。这个测试把它变成一条断言。
 *
 * 运行：
 *   node tests/test-client-id.mjs
 *
 * 断言 6 条：
 *   1. package.json 有 name
 *   2. client.js 里 __ModuleLoader__.load 恰好出现一次
 *   3. 自报 id 是字符串
 *   4. 自报 id === package.json 的 name          ← 核心
 *   5. stripClientSuffix(包名 + '/client') === 自报 id   ← 按宿主口径复算
 *   6. 自报 id 不含空白字符
 */

import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = dirname(fileURLToPath(import.meta.url));
const ROOT = dirname(HERE);

/** 与宿主 stripClientSuffix 同义：去掉结尾的 /client 后缀。 */
function stripClientSuffix(spec) {
    return spec.endsWith('/client') ? spec.slice(0, -7) : spec;
}

/** 从 client.js 源码里取 __ModuleLoader__.load({ id: '...' }) 的 id。 */
function declaredId(source) {
    // 只认第一个 load 调用里的 id；bundle 里可能还有别的 id 字段（比如 register 的 tab id）
    const loadAt = source.indexOf('__ModuleLoader__.load');
    if (loadAt < 0)
        return undefined;
    const tail = source.slice(loadAt);
    const match = tail.match(/\bid\s*:\s*(['"])([^'"]*)\1/);
    return match === null ? undefined : match[2];
}

const results = [];
function check(name, condition, detail) {
    results.push({ name, ok: Boolean(condition), detail });
}

// ---- 读输入 ----

const pkgPath = join(ROOT, 'package.json');
const clientPath = join(ROOT, 'dsh-nx', 'client.js');

const pkg = JSON.parse(readFileSync(pkgPath, 'utf8'));
const source = readFileSync(clientPath, 'utf8');

const packageName = pkg.name;
const id = declaredId(source);
const loadCount = (source.match(/__ModuleLoader__\.load/g) ?? []).length;

// ---- 断言 ----

check('package.json 有 name', typeof packageName === 'string' && packageName.length > 0,
    `name = ${JSON.stringify(packageName)}`);

check('__ModuleLoader__.load 恰好一处', loadCount === 1,
    `出现 ${loadCount} 次`);

check('自报 id 是字符串', typeof id === 'string' && id.length > 0,
    `id = ${JSON.stringify(id)}`);

check('自报 id === package.json name', id === packageName,
    `自报 ${JSON.stringify(id)} vs 包名 ${JSON.stringify(packageName)}`);

// 宿主口径：register() 存 key 用 stripClientSuffix(registration.id)，
// arrive() 用 packageName 查。这里复算 bundle 自报 id 能否命中。
check('stripClientSuffix 能命中自报 id', stripClientSuffix(packageName + '/client') === id,
    `stripClientSuffix(${JSON.stringify(packageName + '/client')}) = ${JSON.stringify(stripClientSuffix(packageName + '/client'))}`);

check('自报 id 不含空白', typeof id === 'string' && !/\s/.test(id),
    `id = ${JSON.stringify(id)}`);

// ---- 输出 ----

const failed = results.filter((r) => !r.ok);
for (const r of results)
    console.log(`${r.ok ? 'ok  ' : 'FAIL'}  ${r.name}  (${r.detail})`);

if (failed.length > 0) {
    console.error(`\n${failed.length}/${results.length} 条断言失败`);
    console.error('客户端 bundle 的 id 必须等于 package.json 的 name，否则客户端半侧会整体静默不加载。');
    process.exit(1);
}
console.log(`\n全部 ${results.length} 条断言通过`);
