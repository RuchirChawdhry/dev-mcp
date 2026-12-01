// Use independent native parsers for JS/TS structure and structural call queries.
import fs from 'node:fs';
import { parseSync } from 'oxc-parser';
import { ast, query } from '@phenomnomnominal/tsquery';
import { parse, Lang } from '@ast-grep/napi';
import { parse as svelteParse } from 'svelte/compiler';

const input = JSON.parse(fs.readFileSync(0, 'utf8'));
const source = input.text;
const symbols = [], references = [], imports = [], calls = [], diagnostics = [];

// Normalize parser offsets into source line numbers.
function lineAt(text, offset) {
  return text.slice(0, Math.max(0, offset)).split('\n').length;
}

// Record consistent symbol names and source ranges from the TypeScript AST.
function inspect(text, filename, lineOffset = 0) {
  const parsed = parseSync(filename, text);
  for (const error of parsed.errors ?? []) diagnostics.push({rule: 'oxc-parse', message: String(error.message ?? 'parse error')});
  const ts = ast(text, filename);
  const selectors = [
    ['FunctionDeclaration', 'function'], ['ClassDeclaration', 'class'],
    ['InterfaceDeclaration', 'interface'], ['TypeAliasDeclaration', 'type'],
    ['EnumDeclaration', 'type'], ['MethodDeclaration', 'function'],
    ['VariableDeclaration:has(ArrowFunction)', 'function'],
    ['VariableDeclaration:has(FunctionExpression)', 'function'],
  ];
  const seen = new Set();
  for (const [selector, kind] of selectors) {
    for (const node of query(ts, selector)) {
      if (!node.name) continue;
      const name = node.name.getText(ts);
      const start = node.getStart(ts), key = start + ':' + name;
      if (seen.has(key)) continue;
      seen.add(key);
      const actualKind = kind === 'function' && /^test_/.test(name) ? 'test' :
        kind === 'function' && /\.(tsx|jsx)$/.test(filename) && /^[A-Z]/.test(name) ? 'component' : kind;
      symbols.push({name, qualified_name: name, kind: actualKind, line: lineAt(text,start)+lineOffset,
        end_line: lineAt(text,node.end)+lineOffset, method:'ast'});
    }
  }
  for (const node of query(ts, 'Identifier')) {
    references.push({name: node.getText(ts), line: lineAt(text,node.getStart(ts))+lineOffset, kind:'identifier'});
  }
  for (const node of parsed.program.body) {
    if (node.type === 'ImportDeclaration') imports.push({name: node.source.value, line: lineAt(text,node.start)+lineOffset});
  }
  const lang = filename.endsWith('.tsx') ? Lang.Tsx : /\.(ts|mts|cts)$/.test(filename) ? Lang.TypeScript : Lang.JavaScript;
  const root = parse(lang, text).root();
  for (const node of root.findAll({rule:{kind:'call_expression'}})) {
    const target = node.field('function');
    if (target) calls.push({name:target.text().slice(0,200),line:node.range().start.line+1+lineOffset});
  }
}
if (input.language === 'svelte') {
  const tree = svelteParse(source, {modern:true});
  const name = input.path.split('/').at(-1).replace(/\.svelte$/, '');
  symbols.push({name,qualified_name:name,kind:'component',line:1,end_line:lineAt(source,source.length),method:'ast'});
  for (const script of [tree.instance, tree.module]) {
    if (script?.content) {
      const start = script.content.start, end = script.content.end;
      inspect(source.slice(start,end), 'component.ts', lineAt(source,start)-1);
    }
  }
} else inspect(source, input.path);
process.stdout.write(JSON.stringify({engine:'oxc+tsquery+ast-grep',symbols:symbols.slice(0,2000),
  references:references.slice(0,4000),imports:imports.slice(0,4000),calls:calls.slice(0,4000),diagnostics:diagnostics.slice(0,100)}));
