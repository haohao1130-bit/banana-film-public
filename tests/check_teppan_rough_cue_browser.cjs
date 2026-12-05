// Real Chromium and the production page, with HTTP responses stubbed.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {chromium} = require('playwright');

const first = '西索正在跳鋼管舞，他現在抓著鋼管緩緩往上。';
const second = '接著上一段，西索開始慢慢在鋼管上轉圈然後慢慢落下。';
const shared = '@圖片1=西索=S1';

(async () => {
  const browser = await chromium.launch(process.env.CHROMIUM_PATH
    ? {executablePath: process.env.CHROMIUM_PATH} : {});
  try {
    const page = await browser.newPage();
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    const writes = [];
    let job;
    await page.route('http://teppan.test/**', async route => {
      const url = new URL(route.request().url());
      const json = body => route.fulfill({json: body});
      const action = url.pathname;
      if (action === '/api/health') return json({teppan_chat: true});
      if (action === '/api/film/kitchen/projects' || action === '/api/film/kitchen/presets') return json([]);
      if (action === '/api/upload') return json({id: 'hisoka'});
      if (action === '/api/film/kitchen/estimate') {
        return json({seconds: 6, clips: 1, windows: [6], render_seconds: 90, source: 'estimate'});
      }
      if (action === '/api/mv/status') return json(job);
      if (action === '/api/film/kitchen/native') {
        const body = route.request().postDataJSON();
        writes.push(body);
        if (body.action === 'validate') return json({valid: true, segments: 1, duration: 6, llm: false});
        if (body.action === 'start') {
          job = {id: 'rough-table', status: 'kitchen_ready', title: '西索', duration: 6,
            request: {...body.settings, teppan_rough_cue: true, teppan_h3_27b: true},
            segments: [{index: 0, status: 'done', preview: '/clip.mp4', seconds: 6, prompt: 'first version'}],
            kitchen: {dishes: [{attempts: [{menu: first, seconds: 6, clips: [0]}]}]}};
        }
        if (body.action === 'append') {
          assert.equal(job.kitchen.dishes[0].selected, 0);
          job.kitchen.dishes.push({attempts: [{menu: second, seconds: 6, clips: []}]});
          job.status = 'planning_story';
        }
        return json(job);
      }
      if (action === '/api/film/kitchen/adopt') {
        job.kitchen.dishes[0].selected = route.request().postDataJSON().attempt;
        return json(job);
      }
      const file = path.join(__dirname, '..', 'banana_mv', 'web', path.basename(action));
      if (!action.startsWith('/api/') && fs.existsSync(file)) return route.fulfill({path: file});
      if (route.request().method() === 'POST') errors.push('Unexpected POST ' + action);
      return route.fulfill({status: 404});
    });

    await page.goto('http://teppan.test/teppan.html');
    await page.click('#native-mode');
    const png = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==', 'base64');
    await page.setInputFiles('#image-picker', {name: 'hisoka.png', mimeType: 'image/png', buffer: png});
    await page.click('#open-shared');
    await page.fill('#shared', shared);
    await page.click('#sheet-shared [data-close]');
    await page.fill('#menu', first);
    await page.waitForFunction(() => document.querySelector('#estimate').textContent.includes('蕉彌估 6.0 秒'));
    await page.click('#cook');
    await page.waitForFunction(() => document.querySelector('#feedback').textContent.includes('格式通過'));
    assert.deepEqual(writes.map(body => body.action), ['validate']);
    await page.click('#native-start');
    await page.waitForFunction(() => document.querySelector('#menu').value === '');
    assert.deepEqual(writes.map(body => body.action), ['validate', 'start']);
    assert.equal(writes[1].rough, true);
    assert.equal(writes[1].settings.kitchen_menu, first);
    assert.equal(writes[1].settings.kitchen_shared_setup, shared);
    assert.equal(writes[1].settings.image_slots[0], 'hisoka');

    await page.click('#open-footage');
    await page.getByRole('button', {name: '採用片段', exact: true}).click();
    await page.click('#close-footage');
    await page.fill('#menu', second);
    await page.click('#cook');
    await page.locator('#estimate').waitFor({state: 'visible'});
    assert.deepEqual(writes.map(body => body.action), ['validate', 'start']);
    await page.click('#native-start');
    await page.waitForFunction(() => document.querySelector('#menu').value === '');
    assert.deepEqual(writes[2], {action: 'append', id: 'rough-table', menu: second, seconds: 'auto'});
    assert.equal(job.segments[0].prompt, 'first version');
    assert.deepEqual(errors, []);
    console.log('Manual rough-CUE Chromium flow passed with stubbed endpoints.');
  } finally {
    await browser.close();
  }
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
