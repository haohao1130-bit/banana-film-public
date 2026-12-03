const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('banana_mv/web/teppan.js', 'utf8');
const html = fs.readFileSync('banana_mv/web/teppan.html', 'utf8');
const first = source.indexOf('const AI_GUIDE = ');
const last = source.indexOf('/* ---------- 一鍵重啟', first);
const looksStart = source.indexOf('function looksLikeActScript(');
const looksEnd = source.indexOf('async function importActScript(', looksStart);
assert.match(html, /class="head-controls"[\s\S]*?id="copy-ai-guide-top"/);
const nodes = new Map();
const $ = id => {
  if (!nodes.has(id)) nodes.set(id, { hidden:true, focus(){this.focused=true;}, select(){this.selected=true;} });
  return nodes.get(id);
};
let copied, blocked=false, fallback, clear;
const ctx = vm.createContext({
  $, navigator:{clipboard:{writeText:async text=>{if(blocked) throw Error('blocked'); copied=text;}}},
  openSheet:id=>{fallback=id;}, clearTimeout:()=>{}, setTimeout:f=>{clear=f;return 1;}
});
vm.runInContext(source.slice(first,last) + source.slice(looksStart,looksEnd),ctx);
(async () => {
  await $('copy-ai-guide-top').onclick({currentTarget:$('copy-ai-guide-top')});
  assert.match(copied,/【共同設定】/);
  assert.match(copied,/【逐鏡稿】/);
  assert.match(copied,/切在動作中間/);
  assert.equal($('copy-ai-guide-top').textContent,'✓ 已複製');
  assert.equal(ctx.isAiGuide(copied),true);
  clear();
  assert.equal($('copy-ai-guide-top').textContent,'一鍵複製給 AI');
  blocked=true;
  await $('copy-ai-guide-top').onclick({currentTarget:$('copy-ai-guide-top')});
  assert.equal(fallback,'sheet-guide');
  assert.equal($('ai-guide-fallback').value,copied);
  assert.equal($('ai-guide-fallback').selected,true);
  assert.equal(ctx.looksLikeActScript('ACT01｜雪夜\n00:00－00:10\n00:00－00:03\n門慢慢打開。'),true);
  assert.equal(ctx.looksLikeActScript('ACT01｜00:00–00:10\n只有當段劇情。'),true);
  assert.equal(ctx.looksLikeActScript('我想討論 ACT01 的劇情？'),false);
  console.log('header copy, same prompt, denied-clipboard fallback, and ACT routes passed');
})().catch(error=>{console.error(error);process.exitCode=1;});
