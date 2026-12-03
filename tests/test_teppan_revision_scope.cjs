const fs=require('node:fs'),vm=require('node:vm'),a=require('node:assert/strict');
const src=fs.readFileSync(process.env.TEPPAN_TEST_FROM_STDIN==='1' ? 0 : require('node:path').join(__dirname,'..','banana_mv','web','teppan.js'),'utf8');
const first=src.indexOf('function scopedStoryboardEdit('),last=src.indexOf('async function directorOrder(',first);
const ctx=vm.createContext({});
vm.runInContext(src.slice(first,last),ctx);
for (const [input,expected] of [
  ['其他不動，只改 ACT03 第 2 鏡：鏡頭拉遠。',{act:2,shot:1}],
  ['修改 ACT 02：換成低機位。',{act:1,shot:null}],
  ['ACT03 第2鏡改用固定機位',{act:2,shot:1}],
  ['先聊，不要改 ACT03 第2鏡',null],
  ['ACT03 第2鏡和 ACT04 第1鏡有什麼不同？',null],
  ['只改 ACT02 第1鏡和 ACT03 第2鏡',{ambiguous:true}],
  ['只改這一鏡',{ambiguous:true}],
  ['先別改 ACT03，聊一下攝影',null],
  ['只改 ACT03 第2鏡、第3鏡',{ambiguous:true}],
]) {
  const actual=ctx.scopedStoryboardEdit(input);
  a.deepEqual(JSON.parse(JSON.stringify(actual)),expected,input);
}
console.log('9 scoped revision intent checks passed')
