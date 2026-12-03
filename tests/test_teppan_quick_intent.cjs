'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const source = fs.readFileSync(path.join(__dirname,'../banana_mv/web/teppan.js'),'utf8');
const context = vm.createContext({});
vm.runInContext(source.slice(source.indexOf('function commandProse('), source.indexOf('function continuationBase(')), context);
const {wantsShortOutline, wantsPlainChat, editsShortOutline, shootingIntent} = context;
for (const condition of [
  wantsShortOutline('先給我看大綱，先別拍。'),
  wantsShortOutline('想先看故事方向，別拍。'),
  !wantsShortOutline('不要看大綱，我想先聊聊。'),
  !wantsShortOutline('我想照大綱開拍。'),
  !wantsShortOutline('他喊「先給我看大綱」'),
  wantsPlainChat('想要更冷一點，你先講講怎麼改就好。'),
  !shootingIntent('他喊「開拍」然後睡著。'),
]) assert.equal(condition,true);
const history = [{role:'assistant',content:'開場：空衣架\n轉折：影子出現\n收尾：影子打卡'}];
assert.equal(editsShortOutline('改成無對白，保留結尾。',history),true);
assert.equal(editsShortOutline('改成無對白，你先講講就好。',history),false);
assert.equal(editsShortOutline('我要先看分鏡，結尾改一下。',history),false);
assert.equal(editsShortOutline('改成無對白，保留結尾。',[]),false);
assert.match(source,/if \(!directorKnown\) return showFeedback/);
console.log('12 lightweight routing and initialization checks passed');
