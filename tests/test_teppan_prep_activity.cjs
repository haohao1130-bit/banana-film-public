const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('banana_mv/web/teppan.js', 'utf8');
const html = fs.readFileSync('banana_mv/web/teppan.html', 'utf8');
const code = source.slice(source.indexOf('function importedPrepView('), source.indexOf('function renderStoryboard()'));
assert.match(html, /id="prep-activity"[\s\S]*id="prep-view-act"/);
const nodes = new Map();
function $(id) {
  if (!nodes.has(id)) nodes.set(id, {hidden:true, textContent:'', dataset:{}});
  return nodes.get(id);
}
let opened=false, selector, scrolled=false;
const prompt = {scrollIntoView(){scrolled=true;}};
const row = {querySelector(){return prompt;}};
$('storyboard-content').querySelector = value => {selector=value;return row;};
let resumed;
const ctx = vm.createContext({$, job:null, pending:false, storyboardShowVersion:'old',
  storyboard:{current:{imported_script:true, version:'plan1', preview_job_id:'preview', windows:Array(18).fill({})},
    simulation:{status:'preparing_h3', prep:{current_act:4, completed:3},
      acts:[{prompt:'one'}, {prompt:'two'}, {prompt:'three'}, {}]}},
  showStoryboard(open){opened=open;},
  storyboardAction(action, body){resumed=[action,body.version];}
});
vm.runInContext(code,ctx);
ctx.renderImportedPrepActivity();
assert.match($('prep-activity-text').textContent, /ACT 04.*已備 3\/18.*未開拍/);
assert.equal($('prep-view-act').textContent,'看 ACT 03 六欄');
$('prep-view-act').onclick();
assert.equal(ctx.storyboardShowVersion,null);
assert.equal(selector,'[data-act="2"]');
assert(opened && row.open && prompt.open && scrolled);
Object.assign(ctx.storyboard.simulation, {prep:{completed:0}, acts:[]});
ctx.renderImportedPrepActivity();
assert.match($('prep-activity-text').textContent, /準備.*0\/18/);
assert.equal($('prep-view-act').textContent,'看分鏡');
Object.assign(ctx.storyboard.simulation, {status:'error',prep:{current_act:4,completed:3}});
ctx.renderImportedPrepActivity();
assert.match($('prep-activity-text').textContent, /ACT 04 備稿未完成/);
assert.equal($('prep-resume').textContent, '從 ACT 04 繼續備稿');
$('prep-resume').onclick();
assert.deepEqual(resumed,['preview_h3','plan1']);
Object.assign(ctx.storyboard.simulation, {status:'simulation_ready', prep:{completed:18}});
ctx.renderImportedPrepActivity();
assert.match($('prep-activity-text').textContent, /18\/18.*尚未開拍/);
ctx.job={status:'running'};
ctx.renderImportedPrepActivity();
assert($('prep-activity').hidden);
console.log('preparation status, progressive prompt jump, failure and completion passed');
