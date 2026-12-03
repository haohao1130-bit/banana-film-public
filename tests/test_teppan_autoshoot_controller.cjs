
const fs=require("fs"),vm=require("vm"),a=require("assert").strict;
const src=fs.readFileSync(require('node:path').join(__dirname,'../banana_mv/web/teppan.js'),'utf8');
const pull=(s,end)=>src.slice(src.indexOf(s),src.indexOf(end,src.indexOf(s)));
const ctx=vm.createContext({console});
const script=[
pull('function commandProse(', 'async function directorOrder('),
pull('function latestDish(', 'function canOrder('),
pull('async function cookPending(', 'async function perform('),
pull('async function refreshStoryboard(', 'async function storyboardAction('),
pull('async function directorOrder(', 'function looksLikeNative(')
].join('\n');
vm.runInContext(script,ctx);
const cases=[
 ["粗CUE：西索坐著把椅子轉過來","shoot"],
 ["蕉彌，幫我拍西索跳椅子舞","shoot"],
 ["延續上一段劇情，接下來鏡頭繞到椅背","continue"],
 ["第二段：沿用椅子開始跳舞","continue"],
 ["先看稿，幫我拍一段",""],
 ["幫我拍一段可以嗎？",""],
 ["不要拍攝，只聊一下",""],
 ["先聊一下，延續上一段",""],
 ["續拍，先不要開拍",""]
];
for(const [s,want] of cases)a.equal(ctx.shootingIntent(s),want,s);
async function run(input, {hasJob=false,selected=false,status='draft',change='',complete=true}={}){
const o={calls:[],posted:[],feedback:[]};
const els={menu:{value:input},shared:{value:""},seconds:{value:"6"}};
const j=hasJob?{id:'j1',status:'kitchen_ready',request:{},segments:[{status:'done',preview:'/previous.mp4',director_plan:{ending:'腳落地'}}],kitchen:{dishes:[{...(selected?{selected:0}:{}),attempts:[{menu:'椅子舞',clips:complete?[0]:[]}]}]}}:null;
Object.assign(ctx,{
job:j,tableId:'table',storyboard:hasJob?{state:'ready',current:{version:'old'}}:null,
pending:false,restoring:false,directorEnabled:true,storyboardAuto:null,storyboardLoading:false,
storyboardFocus:null,storyboardShowVersion:null,storyboardAutoMode:'shoot',pendingOrder:null,directorTurns:[],directorSummary:'',compactedTurns:0,
$:id=>els[id]??{},autoGrow(){},saveTable(){},render(){},showFeedback:t=>o.feedback.push(t),renderDirectorMeter(){},renderProjectOptions(){},savePending(){},jumpLatest(){},scopedStoryboardEdit:()=>null,applyChatBindings(){},applyDraftSetup(){},uploadSlots:async()=>{}, localSlots:[],imageReferences:()=>[], activePreset:null,shootingSnapshot:()=>({seconds:6}),dishSeconds:()=>6,directorOrderSeconds:()=>null,previewable:c=>Boolean(c?.preview),canOrder:()=>true,storyboardTiming:()=>({total:6,cap:6}),
api:async (path,op)=>{
if(path.endsWith('/chat')){o.posted.push(JSON.parse(op.body));return {draft_status:status,shooting:status==='draft'?{total_seconds:6,segment_seconds:6}:null,reply:status==='draft'?'交稿\n```draft\n【00:00 - 00:06】\n鏡頭\n```':'只聊'};}
return ctx.storyboard;
},
startStoryboard:async(...args)=>{o.calls.push(['startStoryboard',...args]);return true;},
prepareStoryboard:async(auto)=>{o.calls.push(['prepare',auto]);ctx.storyboardAuto=auto?ctx.storyboard.current.version:null;ctx.storyboard.state='ready';},
cookStoryboard:async()=>o.calls.push(['storyboard-cook']),
placeOrder:async(menu,seconds,studioTurn)=>{ctx.pendingOrder={menu,seconds,studioTurn,jobId:j?.id};if(change==='source')j.kitchen.dishes[0].attempts[0].clips=[1];},
act:async (path,body)=>{o.calls.push([path,body.attempt]);if(change==='adopt')return false;j.kitchen.dishes[0].selected=body.attempt;return true;},
perform:async (action,fields)=>{o.calls.push([action,fields.seconds]);return true;}
});
await ctx.directorOrder(input);
return o;
}
(async()=>{
let o=await run('粗CUE：拍一段椅子舞');a.equal(o.calls[0][0],'startStoryboard');a.equal(o.calls[0][5],true);
ctx.storyboard={state:'outlined',current:{version:'new'}};ctx.storyboardAuto='new';
await ctx.refreshStoryboard();await ctx.refreshStoryboard();await ctx.refreshStoryboard();a.deepEqual(o.calls.slice(1),[['prepare',true],['storyboard-cook']]);
o=await run('幫我拍椅子舞');ctx.storyboard={state:'ready',current:{version:'old'},error:'沒有寫完'};ctx.storyboardAuto='new';
await ctx.refreshStoryboard();a.equal(o.calls.length,1);
o=await run('先看稿，拍個椅子舞');a.equal(o.calls[0][5],'preview');
o=await run('幫我拍椅子舞',{status:'clarify'});a.equal(o.calls.length,0);
o=await run('延續上一段劇情，接下來椅子翻轉',{hasJob:true});a.deepEqual(o.calls,[['film/kitchen/adopt',0],['append',6]]);
a.match(o.posted[0].draft,/腳落地/);a.match(o.posted[0].history.at(-1).content,/不是重寫上一段/);
o=await run('延續上一段劇情，接下來椅子翻轉',{hasJob:true,selected:true});a.deepEqual(o.calls,[['append',6]]);
o=await run('延續上一段劇情，接下來椅子翻轉',{hasJob:true,complete:false});a.equal(o.posted.length,0);a.equal(o.calls.length,0);
o=await run('延續上一段劇情，接下來椅子翻轉',{hasJob:true,change:'source'});a.equal(o.calls.length,0);
o=await run('延續上一段劇情，接下來椅子翻轉',{hasJob:true,change:'adopt'});a.deepEqual(o.calls,[['film/kitchen/adopt',0]]);
o=await run('改成拍椅子舞，不要鋼管',{hasJob:true});a.deepEqual(o.calls,[['repeat',6]]);
o=await run('改成拍椅子舞，不要鋼管',{hasJob:true,selected:true});a.equal(o.posted.length,0);a.equal(o.calls.length,0);
o=await run('延續上一段，改走低角度',{hasJob:true,status:'chat'});a.equal(o.calls.length,0);
o=await run('寫全片大綱');a.equal(o.posted[0].turn_mode,'outline');a.equal(o.calls.length,0);
o=await run('整理大綱');a.equal(o.posted[0].turn_mode,'outline');a.equal(o.calls.length,0);
o=await run('先聊，這個要怎麼改',{hasJob:true});a.equal(o.posted[0].turn_mode,'discussion');
a.equal(o.calls.length,0);await ctx.directorOrder('開拍');a.deepEqual(o.calls,[]);
o=await run('先看分鏡，續拍上一場，別開拍。',{hasJob:true});
a.equal(o.calls.length,0);a.equal(o.posted[0].turn_mode,'preview');
await ctx.directorOrder('開拍');a.deepEqual(o.calls,[['film/kitchen/adopt',0],['append',6]]);
o=await run('先出個提示詞 分鏡 大概 我看看');a.equal(o.calls[0][5],'preview');
ctx.storyboard={state:'outlined',current:{version:'new'}};ctx.storyboardAuto='new';ctx.storyboardAutoMode='preview';
await ctx.refreshStoryboard();await ctx.refreshStoryboard();a.deepEqual(o.calls.slice(1),[['prepare',false]]);
await ctx.directorOrder('來吧 直接開拍  開拍');a.deepEqual(o.calls.slice(1),[['prepare',false],['storyboard-cook']]);
ctx.storyboard={state:'outlined',current:{version:'new'}};await ctx.directorOrder('開拍');a.deepEqual(o.calls.at(-1),['prepare',true]);
a.equal(ctx.shootingIntent('粗CUE：西索說「跟得上嗎？」'), 'shoot');
a.equal(ctx.shootingIntent('續拍：酷洛洛說「先別開拍」。'), 'continue');
console.log("preview, explicit-start, quoted dialogue and existing flows passed");
})().catch(e=>{console.error(e);process.exitCode=1;});
