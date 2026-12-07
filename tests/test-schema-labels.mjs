/**
 * 用 DSH 真实的参数 schema 编译规则验证 tools.js 里的参数声明。
 *
 * 问题 H 的真实根因（提取自 app.asar，非推测）：
 *   @deepseek-ai/dsh-tools/lib/types/schema.js 的 compileValueSchema()
 *   case 'object' 要求：
 *     if (!Object.hasOwn(input, 'additionalProperties')
 *         || typeof input.additionalProperties !== 'boolean') {
 *       authorError(`${path}.additionalProperties must be explicitly true or false`);
 *     }
 *   即：任何 type:'object' 的参数都必须显式写 additionalProperties: true|false。
 *
 * 注意：这不是「值被丢弃」，而是「作者的 schema 编译失败」—— 后者更严重，
 * 因为它发生在工具注册阶段。
 *
 * 运行：node test-schema-labels.mjs
 */
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));

/* 提取的校验器核心（app.asar → dsh-tools/lib/types/json-schema.js） */
import { checkSchemaNode } from './_schema-core.js';

/** 复刻 types/schema.js 里 object 分支的作者期检查。 */
function authorCompileObject(node, path = 'parameters') {
  if (node.type !== 'object') return 'not-object';
  if (!Object.hasOwn(node, 'additionalProperties')
      || typeof node.additionalProperties !== 'boolean') {
    return `REJECT: ${path}.additionalProperties must be explicitly true or false`;
  }
  return 'OK';
}

/** 复刻参数 schema 的最终校验（json-schema 子集）。 */
function assertSupported(schema) {
  const violations = [];
  checkSchemaNode(schema, 'schema', violations, new Set());
  return violations.length ? 'REJECT: ' + violations.join(' | ') : 'OK';
}

console.log('=== 作者期编译（types/schema.js 的 object 分支）===');
const authorCases = [
  ['旧 labels：type object，无 additionalProperties',
   { type: 'object', description: 'labels map' }],
  ['中间尝试：additionalProperties 是对象',
   { type: 'object', additionalProperties: { type: 'string' } }],
  ['新 labels：additionalProperties true',
   { type: 'object', additionalProperties: true }],
  ['FACE_SPEC 式：properties + false',
   { type: 'object', properties: { radius: { type: 'number' } }, additionalProperties: false }],
];

const authorResults = new Map();
for (const [label, schema] of authorCases) {
  const verdict = authorCompileObject(schema);
  authorResults.set(label, verdict);
  console.log(`  ${label.padEnd(40)} -> ${verdict}`);
}

console.log('');
console.log('=== 最终 schema 校验（json-schema 子集）===');
const finalResults = new Map();
for (const [label, schema] of authorCases) {
  const verdict = assertSupported(schema);
  finalResults.set(label, verdict);
  console.log(`  ${label.padEnd(40)} -> ${verdict}`);
}

console.log('');
let failures = 0;
function check(cond, msg) {
  console.log(`  ${cond ? 'PASS' : 'FAIL'}  ${msg}`);
  if (!cond) failures += 1;
}

console.log('断言');
const oldAuthor = authorResults.get('旧 labels：type object，无 additionalProperties');
const objAPAuthor = authorResults.get('中间尝试：additionalProperties 是对象');
const newAuthor = authorResults.get('新 labels：additionalProperties true');
const faceAuthor = authorResults.get('FACE_SPEC 式：properties + false');

check(oldAuthor.startsWith('REJECT'), '旧 labels 在作者期就被拒（复现问题 H 的根因）');
check(oldAuthor.includes('must be explicitly true or false'), '拒因是缺少必填的 additionalProperties');
check(objAPAuthor.startsWith('REJECT'), '对象形式也拒（只接受 boolean）');
check(newAuthor === 'OK', '新 labels 通过作者期编译');
check(faceAuthor === 'OK', 'FACE_SPEC 式仍然通过（未破坏既有参数）');

check(finalResults.get('新 labels：additionalProperties true') === 'OK', '新 labels 通过最终 schema 校验');

// 真实 tools.js 里 nx_bom_table 的 labels 必须带 additionalProperties
const toolsSrc = readFileSync(join(here, '..', 'dsh-nx', 'lib', 'tools.js'), 'utf8');
const labelsIdx = toolsSrc.indexOf('labels: {');
check(labelsIdx >= 0, 'tools.js 里有 labels 参数');
if (labelsIdx >= 0) {
  // 注释占了不少字符，窗口要够宽
  const block = toolsSrc.slice(labelsIdx, labelsIdx + 1200);
  const found = block.match(/additionalProperties\s*:\s*(true|false)/);
  check(found !== null,
        'labels 的声明里含 additionalProperties: ' +
        (found ? found[0] : '(缺失)'));
  check(!/additionalProperties\s*:\s*\{/.test(block),
        'additionalProperties 不是对象形式（会被拒）');
}

// 扫一遍 tools.js，确认没有别的 object 参数漏了 additionalProperties。
// 用花括号配平来切块，避免注释/长 description 干扰。
console.log('');
console.log('=== 全量扫描 tools.js 的 object 参数 ===');
function blockOf(src, openBrace) {
  let depth = 0;
  for (let i = openBrace; i < src.length; i += 1) {
    const ch = src[i];
    if (ch === '{') depth += 1;
    else if (ch === '}') {
      depth -= 1;
      if (depth === 0) return src.slice(openBrace, i + 1);
    }
  }
  return src.slice(openBrace);
}

const objectParams = [];
const re = /(\w+):\s*\{\s*\n?\s*type:\s*'object'/g;
let m;
while ((m = re.exec(toolsSrc)) !== null) {
  const brace = toolsSrc.indexOf('{', m.index);
  const chunk = blockOf(toolsSrc, brace);
  objectParams.push({
    name: m[1],
    hasAdditionalProperties: /additionalProperties\s*:\s*(true|false)/.test(chunk),
    line: toolsSrc.slice(0, m.index).split('\n').length,
  });
}
for (const p of objectParams) {
  console.log(`  L${String(p.line).padEnd(5)} ${p.name.padEnd(20)} additionalProperties: ${p.hasAdditionalProperties}`);
}
const missing = objectParams.filter((p) => !p.hasAdditionalProperties);
check(missing.length === 0,
      missing.length === 0
        ? `全部 ${objectParams.length} 个 object 参数都声明了 additionalProperties`
        : `还有 ${missing.length} 个缺少: ${missing.map((p) => `${p.name}@L${p.line}`).join(', ')}`);

console.log('');
if (failures) {
  console.log(`失败 ${failures} 项`);
  process.exit(1);
}
console.log('全部通过');
process.exit(0);
