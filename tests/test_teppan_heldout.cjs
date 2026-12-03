
const fs=require('node:fs'),vm=require('node:vm'),a=require('node:assert/strict');
const s=fs.readFileSync(require('node:path').join(__dirname,'../banana_mv/web/teppan.js'),'utf8');
const start=s.indexOf('function commandProse('),end=s.indexOf('function continuationBase(',start);
const c=vm.createContext({});
vm.runInContext(s.slice(start,end),c);
const cases=[
 ['如果讓西索先後退一步，情緒會不會比較順？','chat'],
 ['這邊你有什麼想法','chat'],
 ['我只是想知道這樣接得起來嗎','chat'],
 ['先聊聊看，不用寫任何稿','chat'],
 ['先給我一版分鏡，我看完再決定。','preview'],
 ['可不可以幫我做個分鏡讓我先看？','preview'],
 ['出一版分鏡我過目，不要送出。','preview'],
 ['我們從上一段接下去，讓酷洛洛先開口。','continue'],
 ['照剛才的尾巴接著走，下一段換西索。','continue'],
 ['粗 CUE：西索說「不用交稿，直接開拍？」後側滑。','shoot'],
 ['下一段，酷洛洛抬下巴，不說話。','continue'],
 ['你覺得下一段用低角度還是俯拍？','chat'],
 ['這裡是要重拍，還是能用末五幀接','chat'],
 ['先別拍，讓我看一下分鏡','preview'],
 ['先看分鏡，續拍上一場，別開拍。','preview_continuation'],
 ['這句「可不可以先看分鏡」是西索的台詞，粗 CUE 請拍一段','none']
];
let n=0;
for(const [t,want] of cases){
 const p=c.wantsPreview(t), q=typeof c.discussingCue==='function'&&c.discussingCue(t);
 const next=typeof c.continuationCue==='function'&&c.continuationCue(t);
 const got=q?'chat':p?(next?'preview_continuation':'preview'):(c.shootingIntent(t)||'none');
 if(got===want)n++;else console.log(got+' vs '+want+': '+t);
}
console.log(n+'/'+cases.length);
a.equal(n,cases.length);
