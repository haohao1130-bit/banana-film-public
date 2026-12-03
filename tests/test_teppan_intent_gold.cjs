
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict'),path=require('node:path');
const s=fs.readFileSync(path.join(__dirname,'../banana_mv/web/teppan.js'),'utf8');
const extract=(a,b)=>s.slice(s.indexOf(a),s.indexOf(b,s.indexOf(a)));
const c=vm.createContext({});
vm.runInContext(extract('function commandProse(', 'function continuationBase(')+extract('function scopedStoryboardEdit(', 'function commandProse('),c);
const cueRx=s.match(/const actionText = (.*);/)[1],shootRx=s.match(/const shootCommand = (.*);/)[1];
c.isBare=vm.runInContext('(message)=>('+shootRx+').test('+cueRx+')',c);
const rows=fs.readFileSync(path.join(__dirname,'teppan_intent_gold.jsonl'),'utf8').trim().split(/\r?\n/).map(JSON.parse);
let n=0;
for(const {id,utterance:cue,state,action:wanted} of rows){
 const intent=c.shootingIntent(cue), preview=c.wantsPreview(cue), edit=c.scopedStoryboardEdit(cue);
 const voice=c.commandProse(cue), bare=c.isBare(cue);
 const got=preview?'preview':bare?({ready:'shoot_current',outlined:'finish_draft_and_shoot'}[state]??'blocked'):edit&&!intent?'scoped_edit':intent==='continue'?(state==='completed'?'append':'blocked'):intent==='shoot'&&!/(?:不要|先不|暫不|別)\s*(?:拍|開拍|開炒)/.test(voice)?'draft_and_shoot':intent==='retake'?'retake':'chat';
 assert.equal(got,wanted,id+': '+cue);n++;
}
console.log(n+'/'+rows.length+' intent cases passed');
