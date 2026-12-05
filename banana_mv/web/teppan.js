// 蕉彌鐵板燒：對話式點單。對話紀錄由專案狀態重建，所以重新整理或換手機都能往回捲。
const $ = id => document.getElementById(id);
let directorEnabled = false;
let directorKnown = false;
let directorTurns = [];
const tablesKey = 'banana_teppan_tables_v1';
const activeTableKey = 'banana_teppan_active_table_v1';
const tableFields = ['name', 'shared', 'aspect', 'resolution', 'seconds', 'mode', 'steps', 'sound'];
let tableId = null;
let storedTables = {};
let projectRows = [];
let historyLoadError = '';
let historyTrash = null;
const historyTrashKey = 'banana_teppan_history_trash_v1';
try { historyTrash = JSON.parse(localStorage.getItem(historyTrashKey) || 'null'); } catch { /* no local trash */ }
let storyboard = null, storyboardFocus = null, storyboardAuto = null, storyboardLoading = false, storyboardAutoMode = 'shoot';
let storyboardKey = '', storyboardShowVersion = null, storyboardAt = null;
try { storedTables = JSON.parse(localStorage.getItem(tablesKey) || '{}'); } catch { /* Empty history */ }

function historyBlocked() {
  if (pending || restoring || restarting || (job && stillCooking(job)) || storyboard?.state === 'writing')
    return '這桌正在處理中，可以瀏覽歷史，完成後再切換。';
  if (localSlots.some(item => item?.file && !item.id) || castImage?.file && !castImage.id)
    return '這桌有尚未上傳的圖片。先送出或移除圖片，再切換。';
  return '';
}
function updateHistoryControls() {
  const blocked = historyBlocked();
  const note = $('history-note');
  note.textContent = blocked || historyLoadError;
  note.hidden = !note.textContent;
  $('history-new').disabled = Boolean(blocked);
  for (const item of $('history-list').querySelectorAll('.history-row'))
    item.disabled = Boolean(blocked) || item.getAttribute('aria-current') === 'true';
  for (const item of $('history-list').querySelectorAll('.history-trash, .history-restore'))
    item.disabled = Boolean(blocked);
}

function rememberHistoryTrash(entry) {
  historyTrash = entry;
  if (entry) localStorage.setItem(historyTrashKey, JSON.stringify(entry));
  else localStorage.removeItem(historyTrashKey);
}
async function trashHistory(row) {
  if (historyBlocked()) return;
  const title = row.title || '未命名對話';
  const contents = row.jobId ? '這會把專案、毛片與已匯出的成片移到垃圾桶。' : '這會把這筆草稿移到垃圾桶。';
  if (!window.confirm('刪除「' + title + '」？\n\n' + contents)) return;
  pending = true;
  updateHistoryControls();
  try {
    const tableKeys = Object.keys(storedTables).filter(id =>
      (row.jobId && storedTables[id]?.jobId === row.jobId) || row.id === 'table:' + id);
    const tables = Object.fromEntries(tableKeys.map(id => [id, storedTables[id]]));
    const result = row.jobId ? await post('film/kitchen/trash', {id: row.jobId}, '移到垃圾桶') : {};
    rememberHistoryTrash({token: result.trash_token ?? '', title, tables});
    for (const id of tableKeys) delete storedTables[id];
    localStorage.setItem(tablesKey, JSON.stringify(storedTables));
    if (row.active) resetTableView();
    projectRows = projectRows.filter(item => item.id !== row.jobId);
    historyLoadError = '';
  } catch (error) {
    historyLoadError = error.message;
  } finally {
    pending = false;
    renderProjectOptions();
    render();
  }
}
async function restoreHistoryTrash() {
  const entry = historyTrash;
  if (!entry || historyBlocked()) return;
  pending = true;
  updateHistoryControls();
  try {
    if (entry.token) await post('film/kitchen/restore-trash', {trash_token: entry.token}, '復原專案');
    Object.assign(storedTables, entry.tables);
    localStorage.setItem(tablesKey, JSON.stringify(storedTables));
    rememberHistoryTrash(null);
    await projects();
  } catch (error) {
    historyLoadError = error.message;
  } finally {
    pending = false;
    renderProjectOptions();
    render();
  }
}
function renderProjectOptions() {
  const list = $('history-list');
  const tables = Object.values(storedTables).filter(table => table?.id).sort((a,b) => b.updated - a.updated);
  const linked = new Set(tables.map(table => table.jobId).filter(Boolean));
  const rows = tables.map(table => ({id: 'table:' + table.id, title: table.title, jobId: table.jobId, draft: !table.jobId,
    active: table.id === tableId || (!tableId && table.jobId && table.jobId === job?.id)}));
  for (const row of projectRows) {
    if (!linked.has(row.id)) rows.push({id: row.id, jobId: row.id, title: row.title, active: job?.id === row.id});
  }
  list.replaceChildren(...(rows.length ? rows.map(row => {
    const button = el('button', {text: (row.title || '未命名對話') + (row.active ? ' · 目前' : row.draft ? ' · 草稿' : ''),
      className: 'history-row', attrs: {type: 'button', 'aria-current': String(Boolean(row.active))},
      onClick: () => switchHistory(row.id)});
    const trash = el('button', {text: '🗑', className: 'history-trash', attrs: {type: 'button',
      title: '移到垃圾桶', 'aria-label': '刪除 ' + (row.title || '未命名對話')},
      onClick: () => trashHistory(row)});
    return el('div', {className: 'history-entry', attrs: {role: 'listitem'}}, [button, trash]);
  }) : [el('div', {attrs: {role: 'listitem'}}, [para(historyLoadError ? '無法載入舊桌。' : '還沒有其他對話。', 'muted')])]));
  if (historyTrash) list.append(el('div', {attrs: {role: 'listitem'}}, [
    el('button', {text: '復原剛刪除的專案', className: 'btn history-restore', attrs: {type: 'button', title: historyTrash.title},
      onClick: restoreHistoryTrash})
  ]));
  updateHistoryControls();
}

function saveTable() {
  if (!tableId && !directorTurns.length && !job && !$('menu').value.trim()) return true;
  tableId ||= Date.now().toString(36) + Math.random().toString(36).slice(2, 9);
  const fields = Object.fromEntries(tableFields.map(id => [id, $(id).value]));
  storedTables[tableId] = {
    id: tableId, updated: Date.now(), jobId: job?.id ?? null,
    title: fields.name.trim() || directorTurns.find(t => t.role === 'user')?.content.slice(0, 32) || '新桌',
    turns: directorTurns, summary: directorSummary, compactedTurns, pendingOrder, fields, activePreset,
    storyboardAt, composer: $('menu').value, nativeMode,
    slots: localSlots.map(item => item?.id ? {id: item.id, name: item.name} : null)
  };
  try {
    localStorage.setItem(tablesKey, JSON.stringify(storedTables));
    localStorage.setItem(activeTableKey, tableId);
    return true;
  } catch {
    showFeedback('瀏覽器儲存空間不足，先不要切換，避免工作內容遺失。');
    return false;
  }
}

async function openTable(id, loadedJob = null) {
  const table = storedTables[id];
  if (!table) return;
  tableId = id;
  storyboard = storyboardFocus = storyboardAuto = storyboardShowVersion = null;
  localStorage.setItem(activeTableKey, id);
  directorTurns = table.turns;
  storyboardAt = Number.isInteger(table.storyboardAt) ? table.storyboardAt : directorTurns.length;
  nativeMode = table.nativeMode === true;
  directorSummary = table.summary;
  compactedTurns = table.compactedTurns;
  pendingOrder = table.pendingOrder ?? null;
  savePending();
  $('menu').value = table.composer ?? '';
  autoGrow();
  activePreset = table.activePreset;
  for (const [key, value] of Object.entries(table.fields)) $(key).value = value;
  clearSlots();
  localSlots = table.slots.map(item => item ? {...item, src: 'api/film/kitchen/asset?id=' + encodeURIComponent(item.id)} : null);
  syncPills();
  renderProjectOptions();
  if (table.jobId) {
    restoring = true;
    render();
    if (loadedJob) setCurrentJob(table.jobId, loadedJob);
    else await sync(table.jobId);
  } else {
    localStorage.removeItem(storageKey);
    render();
  }
  jumpLatest();
  void refreshStoryboard();
}
let nativeMode = false;
let directorSummary = '';
let compactedTurns = 0;
let directorThinking = false;
let directorStatus = {phase: 'idle'};
let directorRequestFailed = false;
const storageKey = 'banana_teppan_job';
const pendingKey = 'banana_teppan_pending';
const SLOT_COUNT = 8;
const idle = new Set(['kitchen_ready', 'done', 'error', 'cancelled', 'interrupted']);
const paused = new Set(['error', 'cancelled', 'interrupted']);
let job = null, timer, pending = false, restoring = false, reactionTimer;
let viewEpoch = 0;
let upscaleAvailable = true;   // Colab 沒有 RTX 升頻，伺服器預設會關掉
// 每格：null，或 {file, src, name}（剛選的圖）／{id, src, name}（素材庫裡的圖，例如組合載入的）
let localSlots = Array(SLOT_COUNT).fill(null);
let presets = [], activePreset = '';
let pendingOrder = loadPending();
let chatSignature = '';
let lastStudioArrival = '';
let castImage = null, sharedDirty = false;   // 開桌後換角用的新圖；共同設定框是否有尚未儲存的修改
const CAST_COMMAND = /^\s*(?:(?:取代|替換|換掉|移除|刪除)\s*[@＠]|新增\s*(?:\n|$))/;

const dishMenu = [
  ['🍗', '宮保雞丁'], ['🍲', '三杯雞'], ['🍤', '鳳梨蝦球'], ['🐟', '清蒸石斑'],
  ['🥟', '水晶蝦餃'], ['🍚', '櫻花蝦炒飯'], ['🦀', '避風塘炒蟹'], ['🍖', '糖醋排骨'],
  ['🍜', '紅燒牛肉麵'], ['🥬', '開陽白菜'], ['🍲', '佛跳牆'], ['🦑', '三杯中卷'],
  ['🥩', '黑椒牛柳'], ['🍳', '蟹黃豆腐'], ['🌶️', '麻辣鴨血'], ['🦐', '蒜蓉粉絲蝦'],
  ['🍛', '獅子頭'], ['🍱', '蒲燒鰻魚']
];

function el(tag, options = {}, children = []) {
  const node = document.createElement(tag);
  if (options.text !== undefined) node.textContent = options.text;
  if (options.className) node.className = options.className;
  for (const [key, value] of Object.entries(options.attrs || {})) node.setAttribute(key, value);
  if (options.onClick) node.addEventListener('click', options.onClick);
  for (const child of children) if (child) node.append(child);
  return node;
}
function btn(label, handle, primary = false) {
  return el('button', {text: label, className: 'btn' + (primary ? ' primary' : ''), attrs: {type: 'button'}, onClick: handle});
}
function bubble(role, children, extra = '') {
  return el('div', {className: `msg ${role} ${extra}`.trim()}, children);
}
function para(text, className) {
  return el('p', {text, className});
}
function loadPending() {
  try { return JSON.parse(localStorage.getItem(pendingKey) || 'null'); } catch { return null; }
}
function savePending() {
  try {
    if (pendingOrder) localStorage.setItem(pendingKey, JSON.stringify(pendingOrder));
    else localStorage.removeItem(pendingKey);
  } catch { /* 私密瀏覽等情況可忽略 */ }
}
let feedbackTimer;
function showFeedback(message) {
  clearTimeout(feedbackTimer);
  $('feedback').textContent = message || '';
  const note = $('footage-feedback');
  if (note) { note.textContent = message || ''; note.hidden = !message; }
  if (message) {
    feedbackTimer = setTimeout(() => {
      const staleReplyFailure = directorRequestFailed;
      showFeedback('');
      if (staleReplyFailure) renderDirectorMeter();
    }, 8500);
  } else {
    directorRequestFailed = false;
  }
}

/* ---------- 伺服器 ---------- */
async function api(path, options, stage = '連線到一鍵短片') {
  let response, result;
  try {
    response = await fetch(path, options);
  } catch {
    const next = stage === '送出第一道菜' ? '。重新送出前，請先查看專案清單是否已建立' : '';
    throw Error(stage + '失敗：沒有收到一鍵短片的回應。請確認電腦服務與連線' + next + '。');
  }
  try {
    result = await response.json();
  } catch {
    throw Error(stage + '失敗：未收到可讀取的回應（HTTP ' + response.status + '）。');
  }
  if (!response.ok) throw Error(stage + '失敗：' + (result?.error || 'HTTP ' + response.status));
  return result;
}
function post(action, data, stage = '送出操作') {
  const headers = {'Content-Type': 'application/json'};
  if (['film/kitchen/trash', 'film/kitchen/restore-trash', 'film/kitchen/cascade-retake', 'mv/retake-prompt'].includes(action))
    headers['X-Banana-Control'] = 'teppan-editor';
  return api('api/' + action, {method: 'POST', headers, body: JSON.stringify(data)}, stage);
}

/* ---------- 參考圖 ---------- */
function imageReferences() {
  if (job?.sources?.images) {
    return job.sources.images.map((source, index) => ({slot: index + 1,
      src: 'api/mv/reference?' + new URLSearchParams({id: job.id, image: String(index), v: source})}));
  }
  if (job) {
    let image = 0;
    return (job.request?.image_slots ?? []).flatMap((asset, index) => {
      if (!asset) return [];
      const query = new URLSearchParams({id: job.id, image: String(image++)});
      return [{slot: index + 1, src: 'api/mv/reference?' + query}];
    });
  }
  return localSlots.flatMap((item, index) => item ? [{slot: index + 1, src: item.src, name: item.name}] : []);
}
function fileSlot(file) {
  return {file, src: URL.createObjectURL(file), name: file.name};
}
function releaseSlot(item) {
  if (item?.file) URL.revokeObjectURL(item.src);
}
function clearSlots() {
  localSlots.forEach(releaseSlot);
  localSlots = Array(SLOT_COUNT).fill(null);
}
function addImages(files) {
  for (const file of files) {
    const free = localSlots.indexOf(null);
    if (free < 0) {
      showFeedback('最多 8 張參考圖。');
      break;
    }
    localSlots[free] = fileSlot(file);
  }
  render();
}
function setSlot(index, file) {
  releaseSlot(localSlots[index]);
  localSlots[index] = file ? fileSlot(file) : null;
  if (!file) saveTable();
  render();
}
function renderReferences() {
  const refs = imageReferences();
  $('shared-count').textContent = String(refs.length);
  const attachments = $('attachments');
  attachments.replaceChildren(...refs.map(ref => el('div', {className: 'attachment'}, [
    el('img', {attrs: {src: ref.src, alt: '圖片' + ref.slot}}), el('span', {text: '圖片' + ref.slot})
  ])));
  if (job) {
    attachments.replaceChildren(...(castImage ? [el('div', {className: 'attachment'}, [
      el('img', {attrs: {src: castImage.src, alt: '換角新圖'}}), el('span', {text: '換角新圖'})])] : []));
  }
  attachments.hidden = job ? !castImage : !refs.length;
  const grid = $('references');
  const bySlot = new Map(refs.map(ref => [ref.slot, ref]));
  grid.replaceChildren();
  for (let slot = 1; slot <= SLOT_COUNT; slot++) {
    const ref = bySlot.get(slot);
    const cell = el('div', {className: 'ref-cell'});
    const tile = el('button', {
      className: 'ref-slot' + (ref ? ' filled' : ''),
      attrs: {type: 'button', 'aria-label': ref ? `圖片${slot}，點一下換圖` : `圖片${slot}，空格，點一下加圖`}
    });
    if (ref) tile.append(el('img', {attrs: {src: ref.src, alt: ''}}), el('span', {className: 'ref-label', text: '圖片' + slot}));
    else tile.append(el('span', {text: '＋'}), el('span', {text: '圖片' + slot}));
    if (job) tile.disabled = true;
    else tile.onclick = () => pickInto(slot - 1);
    cell.append(tile);
    if (ref && !job) {
      const clear = el('button', {className: 'ref-clear', text: '✕', attrs: {type: 'button', 'aria-label': `清除圖片${slot}`}});
      clear.onclick = () => setSlot(slot - 1, null);
      cell.append(clear);
    }
    grid.append(cell);
  }
  $('refs-locked').hidden = !job;
}
// 只用一個固定掛在頁面上的選檔元件：手機開相簿要好幾秒，臨時建立的元件可能被回收，選完圖就沒反應。
let pickTarget = null;
function openPicker(index = null) {
  const picker = $('image-picker');
  pickTarget = index;
  picker.multiple = index === null;
  picker.value = '';
  picker.click();
}
function pickInto(index) {
  openPicker(index);
}
function takePicked() {
  const picker = $('image-picker');
  const files = [...picker.files];
  if (!files.length) return;
  const target = pickTarget;
  pickTarget = null;
  picker.value = '';
  showFeedback('');
  const images = files.filter(file => /^image\/(png|jpeg|webp)$/i.test(file.type) || /\.(png|jpe?g|webp)$/i.test(file.name) || !file.type);
  if (images.length < files.length) showFeedback('只支援 PNG、JPG、WebP 圖片；其他格式已略過。');
  if (!images.length) {
    showFeedback('未偵測到支援的圖片格式。');
    return;
  }
  if (job && target === 'append') return appendReferences(images);
  if (job) {
    // 開桌後：這張圖給換角指令用（取代@圖片N／新增）。
    releaseSlot(castImage);
    castImage = images[0] ? fileSlot(images[0]) : null;
    if (castImage) showFeedback('新圖放好了，打「取代@圖片N」或「新增」，下一行寫「@圖片N＝名字＝S代號」。');
    picker.value = '';
    renderReferences();
    return;
  }
  if (target !== null) setSlot(target, images[0]);
  else addImages(images);
}
async function appendReferences(files) {
  if (!job || !canOrder()) return;
  const id = job.id;
  pending = true;
  render();
  try {
    for (const file of files) {
      const asset = await api('api/upload', {method: 'POST',
        headers: {'X-Filename': encodeURIComponent(file.name)}, body: await file.arrayBuffer()}, '上傳參考圖');
      job = await post('film/kitchen/attach_reference', {id, image: asset.id}, '加入圖片槽');
    }
    showFeedback('');
  } catch (error) {
    showFeedback(error.message);
  } finally {
    pending = false;
    render();
  }
}
$('add-image').onclick = event => {
  event.preventDefault();
  if (!canOrder()) return;
  pickTarget = job ? 'append' : null;
  const picker = $('image-picker');
  picker.multiple = true;
  picker.click();
};
$('add-image').addEventListener('keydown', event => {
  if (!['Enter', ' '].includes(event.key)) return;
  event.preventDefault();
  $('add-image').click();
});
$('image-picker').addEventListener('change', takePicked);

/* ---------- @ 選圖 ---------- */
function bindImageMentions(field, fieldLabel) {
  const input = $(field);
  const suggestions = $(field + '-image-suggestions');
  const list = $(field + '-image-list');
  const empty = $(field + '-image-empty');
  const add = $(field + '-image-add');
  let mention = null, composing = false;
  function close() {
    mention = null;
    suggestions.hidden = true;
    input.removeAttribute('aria-activedescendant');
  }
  function select(index, scroll = false) {
    const rows = [...list.children];
    mention.index = index;
    rows.forEach((row, i) => row.setAttribute('aria-selected', String(i === index)));
    if (!rows[index]) return input.removeAttribute('aria-activedescendant');
    input.setAttribute('aria-activedescendant', rows[index].id);
    if (scroll) rows[index].scrollIntoView({block: 'nearest'});
  }
  function insert(slot) {
    if (!mention) return;
    const {start, end} = mention;
    const text = '@圖片' + slot + (/\s/.test(input.value[end] ?? '') ? '' : ' ');
    if (input.value.length - (end - start) + text.length > input.maxLength) return showFeedback(fieldLabel + '已達字數上限。');
    input.setRangeText(text, start, end, 'end');
    close();
    input.focus({preventScroll: true});
    input.dispatchEvent(new Event('input'));
  }
  function update() {
    if (composing || input.disabled || input.selectionStart !== input.selectionEnd) return close();
    const end = input.selectionStart;
    const before = input.value.slice(0, end);
    const match = /[@＠](?:圖片?|图片?|image)?([1-8])?$/i.exec(before);
    if (!match || (match.index > 0 && /[a-z0-9_.]/i.test(before[match.index - 1]))) return close();
    const images = imageReferences();
    const matches = images.filter(ref => !match[1] || ref.slot === Number(match[1]));
    mention = {start: match.index, end, index: 0};
    list.replaceChildren(...matches.map(ref => {
      const option = el('button', {className: 'menu-image-option', attrs: {
        type: 'button', id: field + '-ref-' + ref.slot, role: 'option', tabindex: '-1'}});
      option.onpointerdown = event => event.preventDefault();
      option.onclick = () => insert(ref.slot);
      const label = el('span', {text: '@圖片' + ref.slot});
      if (ref.name) label.append(el('small', {text: ref.name}));
      option.append(el('img', {attrs: {src: ref.src, alt: ''}}), label);
      return option;
    }));
    empty.hidden = matches.length > 0;
    empty.textContent = images.length ? '找不到這個圖號。' : '這桌還沒有參考圖。';
    add.hidden = Boolean(job) || images.length > 0;
    suggestions.hidden = false;
    select(0);
  }
  input.addEventListener('input', event => { if (!event.isComposing) update(); });
  input.addEventListener('click', update);
  input.addEventListener('compositionstart', () => { composing = true; close(); });
  input.addEventListener('compositionend', () => { composing = false; update(); });
  input.addEventListener('blur', event => { if (!suggestions.contains(event.relatedTarget)) close(); });
  input.addEventListener('keydown', event => {
    if (composing || event.isComposing || !mention) return;
    const rows = list.children;
    if (event.key === 'Escape') {
      event.preventDefault();
      close();
    } else if (rows.length && ['ArrowUp', 'ArrowDown', 'Enter'].includes(event.key)) {
      event.preventDefault();
      if (event.key === 'Enter') rows[mention.index].click();
      else select((mention.index + (event.key === 'ArrowUp' ? -1 : 1) + rows.length) % rows.length, true);
    }
  });
  add.onclick = () => { close(); openPicker(); };
  return close;
}
const toolsMenu = document.querySelector('.studio-tools');
toolsMenu?.addEventListener('click', event => {
  if (event.target.closest('button, a')) toolsMenu.open = false;
});
function closeToolsOutside(event) {
  if (toolsMenu?.open && !toolsMenu.contains(event.target)) toolsMenu.open = false;
}
document.addEventListener('pointerdown', closeToolsOutside, true);
document.addEventListener('click', closeToolsOutside, true);
document.addEventListener('keydown', event => {
  if (event.key !== 'Escape' || !toolsMenu?.open) return;
  toolsMenu.open = false;
  toolsMenu.querySelector('summary')?.focus({preventScroll: true});
});
const closeMenuMention = bindImageMentions('menu', '菜單');
const closeSharedMention = bindImageMentions('shared', '共同設定');

/* ---------- 底部面板與參數 ---------- */
function openSheet(id) {
  closeMenuMention();
  for (const sheet of document.querySelectorAll('.sheet')) sheet.hidden = sheet.id !== id;
  $('sheet-backdrop').hidden = false;
  if (id === 'sheet-settings' || id === 'sheet-shared') $(id).scrollTop = 0;
  $(id).querySelector('button')?.focus({preventScroll: true});
}
function closeSheets() {
  closeSharedMention();
  for (const sheet of document.querySelectorAll('.sheet')) sheet.hidden = true;
  $('sheet-backdrop').hidden = true;
  $('open-history').setAttribute('aria-expanded', 'false');
  render();
}
$('open-settings').onclick = () => { syncPills(); openSheet('sheet-settings'); };
$('open-history').onclick = () => {
  openSheet('sheet-history');
  $('open-history').setAttribute('aria-expanded', 'true');
  renderProjectOptions();
  void projects();
};
$('history-new').onclick = () => {
  if (historyBlocked() || saveTable() === false) return;
  resetTableView();
  closeSheets();
  renderProjectOptions();
  void projects();
};
$('open-shared').onclick = $('settings-open-shared').onclick = () => {
  renderReferences(); renderPresets(); fetchPresets(); openSheet('sheet-shared');
};
$('sheet-backdrop').onclick = closeSheets;
for (const close of document.querySelectorAll('[data-close]')) close.onclick = closeSheets;
document.addEventListener('keydown', event => {
  if (event.key === 'Escape' && !$('sheet-backdrop').hidden) closeSheets();
});
for (const group of document.querySelectorAll('.pills')) {
  const target = $(group.dataset.target);
  for (const option of group.querySelectorAll('button')) {
    option.setAttribute('role', 'radio');
    option.onclick = () => {
      if (option.disabled) return;
      const leavingFifteenSecondProfile = group.dataset.target === 'resolution' && singleSegmentCap() >= 15;
      target.value = option.dataset.value;
      if (leavingFifteenSecondProfile && singleSegmentCap() < 15 && $('seconds').value === '15') {
        $('seconds').value = '10';
      }
      syncPills();
      scheduleEstimate();
      render();
    };
  }
}
function singleSegmentCap() {
  const request = job?.request;
  const profileCap = recommendedCap(request ? requestResolution(request) : $('resolution').value);
  return profileCap;
}
function syncPills() {
  const cap = singleSegmentCap();
  const hint = $('seconds-cap-hint');
  hint.hidden = cap >= 15;
  if (cap < 15) hint.textContent = '目前每段最多 ' + cap + ' 秒；15 秒可用於 480P／576P。';
  for (const group of document.querySelectorAll('.pills')) {
    const value = $(group.dataset.target).value;
    for (const option of group.querySelectorAll('button')) {
      if (group.dataset.target === 'seconds') {
        option.disabled = Number(option.dataset.value) > cap;
      }
      option.setAttribute('aria-checked', String(option.dataset.value === value));
    }
  }
}
const WIDE_WIDTHS = {480: 854, 576: 1024, 720: 1280};
function renderWidth(aspect, resolution) {
  return aspect === '16:9' ? WIDE_WIDTHS[resolution] : resolution;
}
function requestResolution(request) {
  const width = Number(request.width);
  if (request.aspect === '16:9') return Number(Object.keys(WIDE_WIDTHS).find(r => WIDE_WIDTHS[r] === width)) || 720;
  return [480, 576, 720].includes(width) ? width : 720;
}
function recommendedCap(resolution = $('resolution').value) {
  return Number(resolution) === 720 ? 10 : 15;
}
function estimateCap() {
  if (nativeMode && job?.request?.teppan_rough_cue) return job.request.segment_seconds;
  return selectedSegmentSeconds() ?? recommendedCap(job ? requestResolution(job.request) : undefined);
}
function selectedSegmentSeconds() {
  const value = Number($('seconds').value);
  return [5, 10, 15].includes(value) && value <= singleSegmentCap() ? value : null;
}
function dishSeconds() { return 'auto'; }
function profileText() {
  const request = job?.request;
  const aspect = request?.aspect ?? $('aspect').value;
  const resolution = request ? requestResolution(request)
    : $('resolution').value;
  const steps = request?.sampling_steps ?? $('steps').value;
  const seconds = $('seconds').value === 'auto' ? '自動估片長' : $('seconds').value + '秒／段';
  const link = (request?.mode ?? $('mode').value) === 'chain5' ? '末五幀' : '首尾幀';
  return `${aspect} · ${link} · ${resolution}P · ${steps}步 · ${seconds}`;
}

/* ---------- 估價 ---------- */
function clipWindows(total, cap = 10) {
  if (cap === 5) return Array(Math.max(1, Math.ceil(total / 5))).fill(5);
  if (total === 5) return [5];
  const minimum = 124 / 24;
  total = Math.max(total, minimum);
  const count = Math.max(1, Math.ceil(total / cap - 1e-9));
  if (count === 1) return [Math.min(total, cap)];
  const tail = total - (count - 1) * cap;
  if (tail >= minimum) return [...Array(count - 1).fill(cap), tail];
  if (tail < 1.5) return Array(count - 1).fill(cap);
  return [...Array(count - 2).fill(cap), (cap + tail) / 2, (cap + tail) / 2];
}
function formatWait(seconds) {
  const minutes = Math.max(1, Math.ceil(seconds / 60));
  return minutes >= 60 ? Math.floor(minutes / 60) + ' 小時 ' + (minutes % 60) + ' 分' : minutes + ' 分鐘';
}
function describeEstimate(result, chosen) {
  if (result.native_h3) {
    return `老闆，這是 H3 全咒，照你寫的 ${result.clips} 段（${result.windows.map(w => w.toFixed(1)).join('／')} 秒）直接上鐵板，不經 9B 改寫，約 ${formatWait(result.render_seconds)}出菜。`;
  }
  if (result.source === 'authored') {
    const spec = result.delivery ?? {};
    const labels = [spec.aspect, spec._resolution && spec._resolution + 'P',
      spec.sampling_steps && spec.sampling_steps + '步'].filter(Boolean);
    return `照拍攝稿：全片 ${result.seconds} 秒，${result.clips} 段（${result.windows.join('／')} 秒）${labels.length ? ' · ' + labels.join(' · ') : ''}。`;
  }
  if (chosen === 'auto') {
    const lead = {authored: '照拍攝稿', declared: '照菜單寫的全片長度', timecode: '照菜單時間碼'}[result.source] || (nativeMode ? '蕉彌估' : '這道我看大概');
    return `老闆，${lead} ${result.seconds.toFixed(1)} 秒，切 ${result.clips} 段（${result.windows.map(w => w.toFixed(1)).join('／')} 秒），約 ${formatWait(result.render_seconds)}出菜。`;
  }
  const windows = clipWindows(chosen, estimateCap());
  return `老闆，這道照你選的 ${chosen} 秒，切 ${windows.length} 段（${windows.map(w => w.toFixed(1)).join('／')} 秒），約 ${formatWait(windows.length * 90)}出菜。我估這份菜單大概要 ${result.seconds.toFixed(0)} 秒。`;
}
let estimateTimer, estimateSerial = 0;
function scheduleEstimate() {
  if ((directorEnabled && !nativeMode) || (nativeMode && looksLikeNative($('menu').value))) {
    clearTimeout(estimateTimer);
    estimateSerial++;
    $('estimate').hidden = true;
    return;
  }
  clearTimeout(estimateTimer);
  const menu = $('menu').value.trim();
  if (!menu || $('menu').disabled) {
    $('estimate').hidden = true;
    return;
  }
  estimateTimer = setTimeout(async () => {
    const serial = ++estimateSerial;
    try {
      const result = await post('film/kitchen/estimate', {menu, segment_seconds: estimateCap()}, '蕉彌估價');
      if (serial !== estimateSerial || $('menu').value.trim() !== menu) return;
      $('estimate').textContent = describeEstimate(result, dishSeconds());
      $('estimate').hidden = false;
    } catch {
      if (serial === estimateSerial) $('estimate').hidden = true;
    }
  }, 450);
}
$('menu').addEventListener('input', () => { scheduleEstimate(); autoGrow(); renderNativeMode(); });
function autoGrow() {
  const menu = $('menu');
  menu.style.height = 'auto';
  menu.style.height = Math.min(menu.scrollHeight, window.innerHeight * 0.4) + 'px';
}

/* ---------- 對話 ---------- */
function latestDish() {
  return job?.kitchen?.dishes.at(-1);
}
function nextAction() {
  if (!job) return 'start';
  const dish = latestDish();
  return dish && dish.selected === undefined ? 'repeat' : 'append';
}
function canOrder() {
  if (pending || restoring) return false;
  if (!job) return true;
  const status = job.status;
  if (job.kitchen?.serving || status === 'done') return false;
  return status === 'kitchen_ready' || paused.has(status);
}
function canChat() {
  return directorEnabled && !pending && !restoring && (canOrder() || paused.has(job?.status));
}
function dishTitle(index) {
  return dishMenu[index % dishMenu.length];
}
function videoNode(src) {
  const node = el('video', {attrs: {controls: '', playsinline: '', preload: 'metadata'}});
  node.src = src;
  return node;
}
function previewable(clip) {
  return clip?.status === 'done' && Boolean(clip.preview);
}
function workingText() {
  const status = job.status;
  const clips = latestDish()?.attempts.at(-1).clips ?? [];
  const done = clips.filter(index => job.segments[index]?.status === 'done').length;
  if (status === 'planning_story') return '蕉彌正在讀菜單、分配每段要演什麼…';
  if (status === 'casting') {
    const p = job.cast_fitting_progress;
    return p ? `蕉彌正在幫 ${p.name}（${p.role}）拍定裝照，${p.index} / ${p.total} 位…` : '蕉彌正在幫新角色拍定裝照…';
  }
  if (status === 'running') return `蕉彌正在炒菜，${done} / ${clips.length} 段完成。`;
  if (status === 'retaking') {
    const list = (job.retake?.indices ?? []).map(i => clipNumber(i)).join('、');
    return `蕉彌正在重炒第 ${list} 段…`;
  }
  return '蕉彌正在準備鐵板…';
}
function clipNumber(index) {
  const clips = latestDish()?.attempts.at(-1).clips ?? [];
  const position = clips.indexOf(index);
  return position < 0 ? index + 1 : position + 1;
}
function latestReadyAttempt(dish) {
  return dish?.attempts.findLastIndex(a => a.clips.length && a.clips.every(i => previewable(job.segments[i]))) ?? -1;
}
function clipEditable(lastDish, workingAttempt, dish) {
  if (!lastDish || !workingAttempt || job.kitchen?.serving) return false;
  return paused.has(job.status) || (job.status === 'kitchen_ready' && dish.selected === undefined);
}
const auditionTakes = new Map();
const auditionKey = clip => job.id + ':' + clip.index;
const selectedTakeId = clip => clip.selected_take ?? 'original';
const pendingTakeId = clip => job.pending_takes?.[String(clip.index)] ?? clip.pending_take ?? selectedTakeId(clip);
function shownTake(clip) {
  const ready = (clip.takes ?? []).filter(take => take.status === 'ready');
  return ready.find(take => take.id === auditionTakes.get(auditionKey(clip)))
    ?? ready.find(take => take.id === pendingTakeId(clip));
}
const clipRewriteDrafts = new Map();
function clipEditor(clip, i, clips, allowContinue = false) {
  const take = shownTake(clip);
  const original = take?.prompt ?? clip.prompt ?? '';
  const prompt = el('textarea', {className: 'prompt-edit', attrs: {rows: '8', 'aria-label': `片段 ${i + 1} 的 H3 提示詞`}});
  prompt.value = original;
  const note = el('textarea', {className: 'note-edit', attrs: {rows: '2', maxlength: '3000',
    placeholder: '哪裡沒熟？例如：小狸不要出現、S5 要看著麻糬', 'aria-label': `片段 ${i + 1} 的修改意見`}});
  const index = clip.index;
  const bases = take ? {bases: {[index]: take.id}} : {};
  const base = take?.id ?? selectedTakeId(clip);
  const key = auditionKey(clip) + ':' + base;
  const source = take?.storyboard ?? clip.director_plan?.event ?? '';
  const chinese = /[\u3400-\u9fff]/u.test(source) && !/^\s*subject_definitions\s*:/i.test(source) ? source : '';
  if (!clipRewriteDrafts.has(key)) clipRewriteDrafts.set(key, {text: chinese, prompt: '', busy: false, error: ''});
  const draft = clipRewriteDrafts.get(key);
  const board = el('textarea', {className: 'board-edit', attrs: {rows: '8', maxlength: '12000',
    'aria-label': '片段 ' + (i + 1) + ' 的中文分鏡', placeholder: '貼上或寫出這一段的逐鏡分鏡…'}});
  board.value = draft.text;
  board.disabled = draft.busy;
  const status = el('p', {className: 'meta', attrs: {role: 'status'}});
  const preview = el('details', {}, [el('summary', {text: '查看這次配好的 H3 提示詞'}), el('pre', {text: draft.prompt})]);
  const order = job.kitchen?.dishes.flatMap(d => d.selected === undefined ? [] : d.attempts[d.selected].clips) ?? [];
  const positionInMaster = order.indexOf(index);
  const bridgeOption = el('input', {attrs: {type: 'checkbox', 'aria-label': 'FL2VA 鎖前後幀'}});
  bridgeOption.checked = Boolean(draft.bridge);
  bridgeOption.onchange = () => { draft.bridge = bridgeOption.checked; };
  const bridgeAvailable = positionInMaster > 0 && positionInMaster < order.length - 1;
  const bridgeRow = bridgeAvailable ? el('label', {className: 'clip-bridge'}, [
    bridgeOption, ' FL2VA 鎖前後幀（上一段尾＋下一段首）'
  ]) : null;
  const submit = btn('補拍第 ' + (i + 1) + ' 段', () => {
    if (!draft.prompt || draft.busy || pending) return;
    act('mv/retake', {indices: [index], bases: {[index]: base}, prompts: {[index]: draft.prompt},
      storyboards: {[index]: draft.text.trim()}, ...(bridgeAvailable && draft.bridge ? {bridge: true} : {})});
  }, true);
  const prepare = btn(draft.busy ? '蕉彌重配中…' : '請蕉彌重配提示詞', async () => {
    if (!board.value.trim() || pending || restoring || draft.busy || !idle.has(job.status)) return;
    const project = job.id;
    const storyboard = board.value.trim();
    draft.text = board.value;
    draft.prompt = '';
    draft.error = '';
    draft.busy = true;
    prepare.textContent = '蕉彌重配中…';
    board.disabled = true;
    refresh();
    try {
      const result = await post('mv/retake-prompt', {id: project, index, base, storyboard}, '重配此段提示詞');
      if (result.index !== index || result.base !== base || !result.prompt?.trim()) throw Error('收到的提示詞不是這一段。');
      draft.prompt = result.prompt;
    } catch (error) {
      draft.error = error.message;
    } finally {
      draft.busy = false;
      if (job?.id === project) { chatSignature = ''; render(); }
    }
  });
  function refresh() {
    prepare.disabled = !board.value.trim() || draft.busy || pending || !idle.has(job.status);
    prepare.classList.toggle('primary', !draft.prompt);
    prepare.setAttribute('aria-busy', String(draft.busy));
    submit.hidden = !draft.prompt;
    submit.disabled = draft.busy || pending || !idle.has(job.status);
    status.textContent = draft.error || (draft.busy ? '只重配這段，尚未開拍。' : draft.prompt
      ? '提示詞已配好，確認後再補拍。' : '只改這一段；重配提示詞不會開拍。');
    preview.hidden = !draft.prompt;
  }
  board.addEventListener('input', () => {
    draft.text = board.value;
    draft.prompt = '';
    draft.error = '';
    refresh();
  });
  refresh();
  const actions = el('div', {className: 'clip-rewrite-bar'}, [
    el('div', {className: 'actions clip-rewrite-actions'}, [prepare, submit]), status
  ]);

  const advancedActions = el('div', {className: 'actions'}, [
    btn('依意見直接補拍', () => {
      if (!note.value.trim()) return showFeedback('先寫一句哪裡要改，蕉彌才知道怎麼重寫。');
      act('mv/retake', {indices: [index], instructions: {[index]: note.value.trim()}, ...bases});
    }),
    btn('用這份 H3 提示詞補拍', () => {
      const edited = prompt.value.trim();
      act('mv/retake', edited && edited !== original.trim()
        ? {indices: [index], prompts: {[index]: edited}, ...bases} : {indices: [index], ...bases});
    })
  ]);
  const advanced = el('details', {className: 'clip-advanced'}, [
    el('summary', {text: '進階：直接改 H3 提示詞'}), prompt, note, advancedActions
  ]);
  const box = el('div', {className: 'clip-editor'}, [
    el('label', {text: '這一段的中文分鏡'}), actions, board, bridgeRow, preview, advanced
  ]);
  const position = clips.indexOf(clip);
  if (allowContinue && position < clips.length - 1 && job.status !== 'done') {
    actions.append(btn('保留這段，重拍後續', () => act('film/kitchen/continue', {index}), true));
  }
  return box;
}
// 上菜後：單段下載、單段升 2K，拿去自己剪。
function servedClipTools(clip, i) {
  const take = shownTake(clip);
  if (!take) return [];
  const upscale = job.clip_upscale;
  const mine = upscale && upscale.index === clip.index && upscale.take === take.id;
  const busy = upscale?.status === 'running' || !idle.has(job.status);   // 按下去時 act() 會再擋 pending
  const nodes = [el('a', {className: 'btn', text: '下載這段',
    attrs: {href: take.preview, download: `片段${i + 1}_V${take.version ?? 1}.mp4`}})];
  if (upscaleAvailable) {
    const raise = btn(mine && upscale.status === 'running' ? '升級 2K 中…' : take.download_2k ? '重升 2K' : '升級這段 2K',
      () => act('mv/upscale-clip', {index: clip.index, take: take.id}));
    raise.disabled = busy;
    nodes.push(raise);
  }
  if (take.download_2k) nodes.push(el('a', {className: 'btn primary', text: '下載這段 2K', attrs: {href: take.download_2k, download: ''}}));
  return [el('div', {className: 'actions'}, nodes),
    mine && upscale.status === 'error' ? para('2K 升級沒成功：' + upscale.error, 'meta') : null];
}
function takeChips(clip) {
  const ready = (clip.takes ?? []).filter(take => take.status === 'ready');
  if (ready.length < 2) return null;
  const chosen = selectedTakeId(clip), queued = pendingTakeId(clip);
  const active = shownTake(clip)?.id ?? queued;
  const chips = el('div', {className: 'actions takes', attrs: {role: 'group', 'aria-label': '試看片段版本'}}, ready.map(take => {
    const status = take.id === chosen ? ' · 已採用' : take.id === queued ? ' · 待合成' : '';
    const chip = btn('V' + (take.version ?? 1) + status, () => {
      auditionTakes.set(auditionKey(clip), take.id);
      chatSignature = '';
      render();
    }, take.id === active);
    chip.setAttribute('aria-pressed', String(take.id === active));
    return chip;
  }));
  const actions = [];
  if (active !== queued) {
    const use = btn(active === chosen ? '保留已採用版' : '選這版合成',
      async () => {
        if (await act('mv/select-take', {index: clip.index, take: active})) {
          auditionTakes.delete(auditionKey(clip));
          chatSignature = '';
          render();
        }
      });
    use.disabled = pending || !idle.has(job.status);
    actions.push(use);
  }
  return el('div', {className: 'take-picker'}, [
    para('試看中：V' + (ready.find(take => take.id === active)?.version ?? 1), 'meta'),
    chips, ...actions
  ]);
}
function combineQueuedTakes() {
  return act('mv/condense', {revision: job.selection_revision});
}
function renderFootageFooter() {
  const foot = $('footage-next');
  const swapped = Object.keys(job?.pending_takes ?? {}).length;
  const dish = latestDish();
  const readyAttempt = latestReadyAttempt(dish);
  const ready = readyAttempt >= 0;
  const first = !job?.video && job?.status === 'kitchen_ready' && ready;
  const adoptedAll = Boolean(job?.kitchen?.dishes.length && job.kitchen.dishes.every(d => d.selected !== undefined));
  const rebuild = Boolean(swapped && (job?.video || adoptedAll));
  foot.hidden = !first && !rebuild;
  if (foot.hidden) { foot.replaceChildren(); return; }
  const selected = dish?.selected !== undefined;
  const action = rebuild ? btn('合成新版', combineQueuedTakes, true)
    : !selected ? btn('採用片段', () => perform('adopt', {attempt: readyAttempt}), true)
    : btn('合成整部片', () => perform('serve', {upscale: false}), true);
  const occupied = restartState.busy || hardwareQueueBusy;
  action.disabled = occupied || pending || !idle.has(job.status) || job.clip_upscale?.status === 'running';
  if (occupied) {
    foot.replaceChildren(action, para('鐵板正在處理另一個工作，空下來就能合成。', 'meta'));
    return;
  }
  const order = job.kitchen?.dishes.flatMap(d => d.selected === undefined ? [] : d.attempts[d.selected].clips) ?? [];
  const source = rebuild && ['chain', 'chain5'].includes(job.request?.mode)
    ? order.findIndex(i => Object.hasOwn(job.pending_takes ?? {}, String(i))) : -1;
  const remaining = source >= 0 ? order.length - source - 1 : 0;
  if (rebuild && remaining > 0 && job.retake?.operation !== 'cascade') {
    action.textContent = '直接合成新版';
    const cascade = btn('接新版尾幀，重拍後面 ' + remaining + ' 段', () => {
      if (!window.confirm('從你選的新版接著拍後面 ' + remaining + ' 段？舊成片會保留。')) return;
      return act('film/kitchen/cascade-retake', {index: order[source], revision: job.selection_revision});
    });
    cascade.disabled = action.disabled;
    foot.replaceChildren(action, cascade, para('直接合成最省時間，但不會重算接縫。', 'meta'));
  } else {
    foot.replaceChildren(action, para(rebuild ? swapped + ' 段待更新，只合成，不重拍。'
      : selected ? '只合成，不重拍。' : '採用後再合成，不會重拍。', 'meta'));
  }
}
function castLogBubbles(d) {
  return (job.kitchen?.cast_log ?? []).filter(entry => entry.dish === d).flatMap(entry => {
    const user = bubble('user', [el('span', {className: 'tag', text: entry.action === 'shared' ? '改共同設定' : '換角'})]);
    if (entry.image_index !== null && entry.image_index !== undefined && entry.action !== 'remove') {
      user.append(el('div', {className: 'thumbs'}, [el('img', {attrs: {
        src: `api/mv/reference?id=${encodeURIComponent(job.id)}&image=${entry.image_index}&v=${encodeURIComponent(job.sources?.images?.[entry.image_index] ?? '')}`,
        alt: '@圖片' + entry.picture}})]));
    }
    user.append(para(entry.command || '手動修改共同設定'));
    return [user, bubble('bot', [para(entry.reply), para('共同設定已更新，可以按輸入框旁的「共同設定」查看。', 'meta')])];
  });
}
async function act(path, data) {
  if (pending || restoring || !job) return false;
  pending = true;
  showFeedback('');
  render();
  try {
    await post(path, {id: job.id, ...data});
    await sync(job.id);
    return true;
  } catch (error) {
    showFeedback(error.message);
    return false;
  } finally {
    pending = false;
    render();
  }
}
function stuckBubble(clip, position) {
  const prompt = el('textarea', {className: 'prompt-edit', attrs: {rows: '8',
    placeholder: '9B 還沒寫出草稿。可以直接貼一份完整的 H3 提示詞，或按下面請蕉彌開 Thinking 重寫。',
    'aria-label': `片段 ${position + 1} 的 H3 提示詞`}});
  prompt.value = clip.draft ?? '';
  const editor = el('div', {className: 'clip-editor'}, [prompt, el('div', {className: 'actions'}, [
    btn('用這個提示詞炒', () => {
      if (!prompt.value.trim()) return showFeedback('先貼上或補好這段的提示詞。');
      act('film/kitchen/clip_prompt', {index: clip.index, prompt: prompt.value});
    }, true),
    btn('蕉彌開 Thinking 重寫', () => act('film/kitchen/clip_rethink', {index: clip.index}))
  ])]);
  return bubble('bot', [
    el('div', {className: 'raw-dish', attrs: {role: 'img', 'aria-label': '一盤還沒熟的菜'}, text: '🥩'}),
    para(`第 ${position + 1} 段還沒熟！要自己補調味，還是叫蕉彌開大火重炒？`),
    para(clip.draft ? '下面是 9B 最後一版草稿，改好按「用這個提示詞炒」；或讓蕉彌只為這段開 Thinking 重寫。'
      : '這段還沒有草稿：可以直接貼提示詞，或讓蕉彌只為這段開 Thinking 重寫。', 'meta'),
    editor
  ], 'wide stuck');
}
function castBubble(refs) {
  const fitting = refs.every(ref => ref.source === 'fitting');
  return bubble('bot', [
    para(fitting ? '沒有圖的新角色，先拍了定裝照，後面的段都照這個長相：'
      : '幫沒有圖的新角色從畫面抓了一張提示圖，後面的段都照這個長相：'),
    el('div', {className: 'thumbs cast'}, refs.map(ref => el('figure', {}, [
      el('img', {attrs: {src: `api/mv/reference?id=${encodeURIComponent(job.id)}&image=${ref.image_index}&v=${ref.sha256.slice(0, 8)}`,
        alt: `${ref.name}（${ref.role}）提示圖`}}),
      el('figcaption', {text: `${ref.role} ${ref.name}・@圖片${ref.picture}`})
    ])))
  ]);
}
function finalVersionHistory(state) {
  const versions = (state.final_versions ?? []).filter(row => row.download)
    .sort((a, b) => b.version - a.version);
  if (!versions.length) return null;
  const history = el('details', {className: 'final-history', attrs: {'data-final-history': state.id}},
    [el('summary', {text: `合成歷史（${versions.length} 個版本）`})]);
  let active = null;
  function closePreview() {
    if (!active) return;
    active.video.pause();
    active.video.remove();
    active.button.textContent = '試看';
    active.button.setAttribute('aria-pressed', 'false');
    active = null;
  }
  history.addEventListener('toggle', () => { if (!history.open) closePreview(); });
  const date = new Intl.DateTimeFormat('zh-TW', {month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false});
  for (const version of versions) {
    const is2k = version.reason === 'upscale_1440p';
    const title = 'V' + version.version + (is2k
      ? `・2K${version.source_master ? `（由 V${version.source_master} 升頻）` : ''}`
      : version.reason === 'face_refine' ? '・修臉版' : '・原尺寸母片');
    const current = version.version === state.current_master;
    const info = [current ? '目前母片' : '', Number.isFinite(version.created) ? date.format(version.created * 1000) : ''].filter(Boolean).join(' · ');
    const row = el('article', {className: 'final-history-row', attrs: {'data-final-version': version.version}});
    const preview = btn('試看', () => {
      const same = active?.button === preview;
      closePreview();
      if (same) return;
      $('final-film-content').querySelectorAll('video').forEach(video => video.pause());
      const video = videoNode(version.download);
      video.setAttribute('aria-label', title);
      row.append(video);
      preview.setAttribute('aria-pressed', 'true');
      preview.textContent = '收起試看';
      active = {button: preview, video};
    });
    preview.setAttribute('aria-pressed', 'false');
    row.append(el('strong', {text: title}), para(info, 'meta'),
      el('div', {className: 'actions'}, [preview,
        el('a', {className: 'btn', text: '下載 V' + version.version, attrs: {href: version.download, download: ''}})]));
    history.append(row);
  }
  return history;
}

function buildMessages(footage, finalFilm) {
  const nodes = [];
  nodes.push(bubble('bot', [para(job
    ? '老闆歡迎回來！往上捲可以看這桌的點單紀錄。'
    : '老闆歡迎光臨！先按 ＋ 丟角色圖，或直接跟我說想拍什麼。秒數、比例在「拍攝設定」裡。')]));
  if (job) {
    const dishes = job.kitchen?.dishes ?? [];
    const working = !idle.has(job.status);
    dishes.forEach((dish, d) => {
      const [icon, fallback] = dishTitle(d);
      const lastDish = d === dishes.length - 1;
      const latestReady = latestReadyAttempt(dish);
      dish.attempts.forEach((attempt, v) => {
        const lastAttempt = v === dish.attempts.length - 1;
        const user = bubble('user', [], '');
        if (d === 0 && v === 0) {
          const refs = imageReferences();
          if (refs.length) user.append(el('div', {className: 'thumbs'}, refs.map(ref =>
            el('img', {attrs: {src: ref.src, alt: '圖片' + ref.slot}}))));
        }
        user.append(el('span', {className: 'tag', text: `第 ${d + 1} 道` + (v ? `・重炒第 ${v + 1} 版` : '') +
          (attempt.estimated ? '・蕉彌估秒' : `・${attempt.seconds} 秒`)}), storyboardDraftLink('menu-' + d + '-' + v, '查看這版菜單'));
        if (lastAttempt && v === 0) user.id = 'dish-' + d;
        nodes.push(user);

        const clips = attempt.clips.map(index => job.segments[index]);
        const previews = clips.flatMap((clip, i) => previewable(clip) ? [{clip, i}] : []);
        const ready = previews.length > 0 && previews.length === clips.length;
        const accepted = dish.selected === v;
        const canChoose = lastDish && dish.selected === undefined && job.status === 'kitchen_ready';
        const castRefs = (job.cast_refs ?? []).filter(ref => ref.source === 'fitting'
          ? d === 0 && v === 0 : clips.some(clip => clip?.index === ref.segment));
        const fittings = castRefs.filter(ref => ref.source === 'fitting'), grabbed = castRefs.filter(ref => ref.source !== 'fitting');
        if (fittings.length) nodes.push(castBubble(fittings));
        if (previews.length) {
          const total = clips.reduce((sum, clip) => sum + (clip.seconds || 0), 0);
          const head = !ready ? `已出菜 ${previews.length} / ${clips.length} 段，可以先試看：`
            : accepted ? `${icon} 已採用這版「${fallback}」`
            : dish.selected !== undefined ? '這版沒有採用。'
            : `炒好了！${clips.length} 段、共 ${total.toFixed(1)} 秒` + (attempt.native_h3 ? '（H3 全咒直上）' : '') + '，先試試看：';
          const fallbackActive = job.status === 'kitchen_ready' && v === latestReady;
          const adoptedBeforeAssembly = accepted && job.status === 'kitchen_ready' && !job.kitchen?.serving;
          const editable = adoptedBeforeAssembly || clipEditable(lastDish, lastAttempt || fallbackActive, dish);
          const grid = el('div', {className: 'clips'}, previews.map(({clip, i}) => {
            const take = shownTake(clip);
            const box = el('div', {className: 'clip', attrs: {'data-clip-index': String(clip.index)}}, [videoNode(take?.preview ?? clip.preview),
              el('span', {className: 'meta', text: `片段 ${i + 1} · ${clip.seconds.toFixed(1)} 秒` + (take?.version > 1 ? ` · V${take.version}` : '')})]);
            // 已上菜的整桌：每段還能補拍、換版、單獨下載或升 2K。
            const served = job.status === 'done' && accepted && Boolean(job.video);
            if (editable || served) box.append(takeChips(clip) ?? document.createTextNode(''));
            const prompt = take?.prompt ?? clip.prompt;
            if (served) box.append(...servedClipTools(clip, i).filter(Boolean));
            if (editable) box.append(el('details', {className: 'clip-retake', attrs: {'data-clip-retake': d + ':' + v + ':' + i}},
              [el('summary', {text: '補拍這段'}), clipEditor(clip, i, clips, lastAttempt && !accepted)]));
            else if (served) box.append(el('details', {className: 'clip-retake', attrs: {'data-clip-retake': d + ':' + v + ':' + i}},
              [el('summary', {text: '補拍這段'}), clipEditor(clip, i, clips)]));
            else if (prompt) box.append(el('details', {}, [el('summary', {text: 'H3 提示詞'}), el('pre', {text: prompt})]));
            return box;
          }));
          const children = [para(head), grid];
          if (ready && canChoose && v === latestReady) {
            children.push(el('div', {className: 'actions footage-inline-primary'}, [
              btn('採用', () => perform('adopt', {attempt: v}), true)
            ]));
            children.push(el('details', {className: 'whole-retake'}, [
              el('summary', {text: '整道重拍選項'}),
              para('以下會重做整道，不是只補拍一段。', 'meta'),
              el('div', {className: 'actions'}, [
                btn('照原稿重拍整道', () => perform('repeat', {menu: attempt.menu, seconds: attempt.estimated ? 'auto' : attempt.seconds})),
                btn('先改菜單', () => { showFootage(false); editMenu(attempt); })
              ])
            ]));
          } else if (ready && canChoose) {
            children.push(el('div', {className: 'actions'}, [btn('採用這版', () => perform('adopt', {attempt: v}))]));
          }
          const preview = bubble('bot', children, 'wide');
          preview.id = `dish-preview-${d}-${v}`;
          footage.push(preview);
        }
        if (grabbed.length) nodes.push(castBubble(grabbed));
        if (!ready && lastDish && lastAttempt && working && !job.kitchen?.serving) {
          nodes.push(bubble('bot', [el('span', {className: 'typing', attrs: {'aria-hidden': 'true'}}, [el('i'), el('i'), el('i')]),
            para(workingText())], 'production-bubble'));
        } else if (!ready && lastDish && lastAttempt && paused.has(job.status) && !job.kitchen?.serving) {
          const stuck = clips.find(clip => clip && clip.status !== 'done');
          if (stuck) nodes.push(stuckBubble(stuck, clips.indexOf(stuck)));
          nodes.push(bubble('bot', [
            para(job.status === 'error' ? '鐵板出了點狀況，完成的毛片都保存了。' : '已停爐，完成的毛片都保存了。'),
            job.error ? para(job.error, 'meta') : null,
            para('只修一段：打開毛片，按「補拍這段」。要讓後面的段落跟著新版本重拍，再按「保留這段，重拍後續」。', 'meta'),
            el('div', {className: 'actions'}, [
              btn('繼續製作', () => act('film/kitchen/continue', {}), true),
              btn('改菜單再炒', () => editMenu(attempt))
            ])
          ], 'error'));
        } else if (!previews.length) {
          const reason = lastDish && lastAttempt && job.error ? job.error : '';
          nodes.push(bubble('bot', [para('這版沒拍完。已完成的舊版仍可在「毛片」試看、補拍與採用。'),
            reason ? para(reason, 'meta') : null]));
        }
      });
      nodes.push(...castLogBubbles(d));
    });
    const dish = latestDish();
    if (job.status === 'kitchen_ready' && dish?.selected !== undefined && !job.kitchen?.serving) {
      finalFilm.push(bubble('bot', [para('片段已採用。請到「毛片」合成原尺寸成片。'), btn('回毛片合成', () => showFootage(true))]));
    }
    if (job.kitchen?.serving && !job.video) {
      if (working) finalFilm.push(bubble('bot', [
        para(job.status === 'upscaling_1080p' ? '升丹 2K 中…' : '正在合成整部影片…')
      ]));
      else if (paused.has(job.status)) finalFilm.push(bubble('bot', [para('合成成片時出了狀況。'),
        job.error ? para(job.error, 'meta') : null,
        el('div', {className: 'actions'}, [btn('繼續合成', () => perform('resume'), true)])], 'error'));
    }
    if (job.video) {
      // 只認目前這部的 2K；用新版重新上菜後，舊 2K 不算數。
      const upscale = job.final_stale ? null : job.final_versions?.findLast(row =>
        row.reason === 'upscale_1440p' && row.source_master === job.current_master);
      const src = upscale?.download || job.video;
      const links = [el('a', {className: 'btn primary', text: upscale ? '下載 2K 成片' : '下載成片',
        attrs: {href: src, download: ''}})];
      if (upscale) links.push(el('a', {className: 'btn', text: '下載原尺寸母片', attrs: {href: job.video, download: ''}}));
      const swapped = Object.keys(job.pending_takes ?? {}).length;
      const idleNow = idle.has(job.status) && job.clip_upscale?.status !== 'running';
      const redo = [];
      if (swapped) {
        redo.push(para('已選新版，請到「毛片」合成。舊片仍可下載。','meta'));
      } else if (!upscale && upscaleAvailable && job.status === 'done') {
        const whole = btn('整部升丹 2K', () => act('mv/upscale', {}));
        whole.disabled = !idleNow;
        redo.push(el('div', {className: 'actions'}, [whole]));
      }
      finalFilm.push(bubble('bot', [para('滿漢全席上桌！整部片在這裡：'), videoNode(src), el('div', {className: 'actions'}, links),
        job.upscale_error ? para('2K 升頻未完成，母片可下載。' + job.upscale_error, 'meta') : null,
        el('div', {className: 'actions'}, [btn('回毛片補拍', () => showFootage(true))]),
        ...redo], 'wide final'));
      const history = finalVersionHistory(job);
      if (history) finalFilm.push(history);
      if (['assembling', 'upscaling_1080p'].includes(job.status)) {
        nodes.push(bubble('bot', [el('span', {className: 'typing', attrs: {'aria-hidden': 'true'}}, [el('i'), el('i'), el('i')]),
          para(job.status === 'upscaling_1080p' ? '蕉彌正在大火收汁，整部升級 2K 中…' : '蕉彌正在用新版重新上菜…')], 'production-bubble'));
      }
    }
  }
  const planCard = storyboardChatCard();
  const at = Math.min(storyboardAt ?? directorTurns.length, directorTurns.length);
  let pendingShown = false;
  let version = 0;
  directorTurns.forEach((turn, index) => {
    if (planCard && index === at) nodes.push(planCard);
    const children = [];
    const thumbnails = (Array.isArray(turn.studioImages) ? turn.studioImages : [])
      .filter(ref => typeof ref?.src === 'string' && /^api\/(?:film\/kitchen\/asset|mv\/reference)\?/.test(ref.src));
    if (turn.role === 'user' && thumbnails.length) children.push(el('div', {className: 'thumbs'}, thumbnails.map(ref =>
      el('img', {attrs: {src: ref.src, loading: 'lazy', alt: '參考圖片 ' + ref.slot}}))));
    if (isPastedStoryboard(turn)) {
      children.push(storyboardDraftLink('original-' + index, '查看你貼的分鏡稿'));
    } else {
      children.push(para(turn.content));
    }
    if (turn.role === 'assistant' && turn.studioDraft) {
      const liveOrder = (!storyboard || job) && (!job || canOrder()) && pendingOrder?.studioTurn === index &&
        pendingOrder.menu === turn.studioDraft;
      if (liveOrder) pendingShown = true;
      const order = pendingOrder;
      children.push(storyboardDraftLink('turn-' + index, '查看分鏡稿 V' + (++version)));
      if (liveOrder) children.push(el('div', {className: 'actions'}, orderActions(order)));
    }
    nodes.push(bubble(turn.role === 'user' ? 'user' : 'bot', children, 'dialogue-turn'));
  });
  if (planCard && at === directorTurns.length) nodes.push(planCard);
  if ((!storyboard || job) && !pendingShown && pendingOrder && (!job || canOrder())) {
    const order = pendingOrder;
    nodes.push(bubble('bot', [para('有一份待確認的拍攝稿。'),
      storyboardDraftLink('pending', '查看待確認分鏡'), el('div', {className: 'actions'}, orderActions(order))], 'wide'));
  }
  const update = latestProductionReply();
  if (update) nodes.push(update);
  return nodes;
}
function latestProductionReply() {
  const retake = job?.retake;
  if (!job || !idle.has(job.status)) return null;
  if (retake?.status === 'error' && retake.error) {
    return bubble('bot', [para(retake.operation === 'condense' ? '合成新版沒成功，舊片保留。' : '這次補拍沒成功，舊片保留。'),
      para(retake.error, 'meta')], 'error');
  }
  if (retake?.status === 'done' && retake.operation !== 'condense') {
    const ids = retake.indices ?? [];
    if (retake.operation === 'cascade') return bubble('bot', [para('後面 ' + ids.length + ' 段已接新版重拍，可先看毛片再合成。舊成片沒換掉。'),
      btn('查看新版毛片', () => showFootage(true))], 'production-reply');
    const index = ids.length === 1 ? ids[0] : null;
    const version = job.segments?.[index]?.takes?.find(t => t.id === retake.takes?.[String(index)]);
    if (Number.isInteger(index) && version?.status === 'ready') {
      const n = clipNumber(index);
      return bubble('bot', [para('第 ' + n + ' 段補拍完成' + (version.version ? ' · V' + version.version : '') + '。原本採用的版本沒變。'),
        btn('查看第 ' + n + ' 段新版', () => {
          auditionTakes.set(auditionKey(job.segments[index]), version.id);
          chatSignature = '';
          render();
          showFootage(true);
          $('footage-clips').querySelector('[data-clip-index="' + index + '"]')?.scrollIntoView({block: 'start'});
        })], 'production-reply');
    }
    if (ids.length > 1) return bubble('bot', [para(ids.length + ' 段補拍完成。'),
      btn('查看毛片', () => showFootage(true))], 'production-reply');
  }
  if (job.status === 'done' && job.video) {
    return bubble('bot', [para('成片已合成。'),
      btn('看成片', () => showFinalFilm(true))], 'production-reply');
  }
  return null;
}
function isPastedStoryboard(turn) {
  return turn.role === 'user' && turn.content.length >= 250 &&
    (/(?:^|\n)\s*(?:【\s*\d+:\d+\s*[-–—~～]|(?:ACT|CLIP)\s*\d+|鏡頭\s*\d+)/im.test(turn.content)
     || /^\s*subject_definitions\s*:/i.test(turn.content));
}
function storyboardDraftLink(id, title) {
  return btn(title, () => {
    showStoryboard(true);
    const row = $('storyboard-content').querySelector('[data-draft-entry="' + id + '"]');
    if (row) {
      row.open = true;
      row.scrollIntoView({block: 'start'});
    }
  });
}
function storyboardDraftArchive() {
  const rows = [];
  let version = 0;
  let pendingCovered = false;
  for (const [d, dish] of (job?.kitchen?.dishes ?? []).entries()) {
    for (const [v, attempt] of dish.attempts.entries()) {
      if (attempt.menu) rows.push(['menu-' + d + '-' + v, '第 ' + (d + 1) + ' 道・菜單 V' + (v + 1), attempt.menu]);
    }
  }
  directorTurns.forEach((turn, index) => {
    if (isPastedStoryboard(turn)) rows.push(['original-' + index, '你貼的分鏡原稿', turn.content]);
    if (turn.role === 'assistant' && turn.studioDraft) {
      if (pendingOrder?.studioTurn === index && pendingOrder.menu === turn.studioDraft) pendingCovered = true;
      rows.push(['turn-' + index, '蕉彌分鏡稿 V' + (++version), turn.studioDraft]);
    }
  });
  if (pendingOrder?.menu && !pendingCovered)
    rows.push(['pending', '待確認分鏡', pendingOrder.menu]);
  return rows;
}
function orderActions(order) {
  const stillCurrent = () => pendingOrder === order && (!storyboard || Boolean(job));
  return [
    btn(order.continuation ? '續拍下一段' : (!job && directorEnabled && storyboardTiming(order.menu) ? '查看大綱' : '這版開炒'),
      () => { if (stillCurrent()) return cookPending(); }, true),
    order.hung ? null : btn('掛單', () => { if (stillCurrent()) { order.hung = true; savePending(); render(); } }),
    btn('收回編輯', () => {
      if (!stillCurrent()) return;
      $('menu').value = order.menu;
      pendingOrder = null;
      savePending();
      saveTable();
      autoGrow();
      scheduleEstimate();
      render();
      $('menu').focus();
    })
  ];
}
function storyboardChatCard() {
  if (!storyboard?.current?.outline) return storyboard?.error
    ? bubble('bot', [para(storyboard.error), btn('重試大綱', () => storyboardAction('resume'))]) : null;
  const plan = storyboard.current;
  const state = storyboardSettingsChanged() ? 'stale' : storyboard.state;
  const actions = [btn('打開分鏡', () => { storyboardShowVersion = null; showStoryboard(true); })];
  if (state === 'outlined') actions.push(btn('開始備料', () => prepareStoryboard(false), true));
  else if (['failed', 'interrupted'].includes(state)) actions.push(btn('繼續備料', () => storyboardAction('resume')));
  else if (canCookStoryboard(plan)) actions.push(btn('這版開炒', () => cookStoryboard(plan.version), true));
  return bubble('bot', [el('section', {className: 'studio-card'}, [
    el('div', {className: 'studio-card-head'}, [el('strong', {text: '全片大綱與分鏡'}),
      el('span', {className: 'studio-version', text: plan.version.slice(0, 6)})]),
    para(state === 'stale' ? '拍攝設定已變更，請重新產生大綱。' :
      plan.settings.max_seconds + ' 秒 · 分鏡 ' + plan.acts.length + '/' + plan.windows.length, 'meta'),
    storyboard.error ? para(storyboard.error, 'meta') : null,
    el('div', {className: 'actions'}, actions)
  ])], 'wide');
}
function jumpLatest() {
  const chat = $('chat');
  chat.scrollTop = chat.scrollHeight;
  $('jump-latest').hidden = true;
}
$('jump-latest').onclick = jumpLatest;
$('chat').addEventListener('scroll', () => {
  const chat = $('chat');
  if (chat.scrollHeight - chat.scrollTop - chat.clientHeight < 64) $('jump-latest').hidden = true;
}, {passive: true});
function renderChatActivity() {
  $('counter').dataset.drafting = String((directorThinking && directorStatus.phase !== 'offline') ||
    storyboard?.state === 'writing' || importedPrepView()?.tone === 'active');
  renderImportedPrepActivity();
  const row = $('chat-activity');
  const phase = directorStatus.phase;
  const labels = {connecting: '送出中', loading: '載入 27B', context: '整理上下文',
    thinking: '正在想怎麼拍', tools: '查資料', releasing: '釋放顯存', offline: '後端未回應'};
  const plan = storyboard?.current;
  let label = '';
  if (directorThinking) label = labels[phase] || '正在想怎麼拍';
  else if (storyboard?.state === 'writing') label = !plan.outline ? '正在寫大綱' : plan.revision
    ? '正在修改 ACT ' + (plan.revision.act + 1)
    : `正在備料 ${Math.min(plan.acts.length + 1, plan.windows.length)}/${plan.windows.length}`;
  else if (job && !idle.has(job.status)) label = workingText().replace(/…$/, '');
  const message = label ? '蕉彌 · ' + label : '';
  const text = $('chat-activity-text');
  if (text.textContent === message && row.hidden === !message) return;
  const chat = $('chat');
  const nearBottom = chat.scrollHeight - chat.scrollTop - chat.clientHeight < 160;
  text.textContent = message;
  row.hidden = !message;
  row.dataset.waiting = String(phase === 'offline' && directorThinking);
  if (nearBottom) chat.scrollTop = chat.scrollHeight;
}
function renderChat() {
  renderChatActivity();
  const status = job?.status;
  const dishes = job?.kitchen?.dishes ?? [];
  const signature = JSON.stringify([job?.id, status, job?.error, job?.video, job?.final_versions?.map(row => [row.version, row.download]), job?.kitchen,
    dishes.map(dish => dish.attempts.map(a => a.clips.map(i => [job.segments[i]?.preview, job.segments[i]?.status, Boolean(job.segments[i]?.prompt)]))),
    job?.upscale_error, job?.final_stale, upscaleAvailable, storyboard, storyboardSettingsChanged(), directorTurns, directorThinking, pendingOrder, Boolean(job) && workingText(), $('upscale').checked, imageReferences().map(ref => ref.src), job?.cast_refs?.length,
    job?.pending_takes, job?.retake, job?.kitchen?.cast_log?.length, (job?.segments ?? []).map(seg => seg.draft?.length ?? 0),
    job?.clip_upscale, job?.current_master, job?.selection_revision, storyboardAt, pending, restoring,
    dishes.map(dish => dish.attempts.map(a => a.clips.map(i => (job.segments[i]?.takes ?? []).map(t => [t.id, t.status, Boolean(t.download_2k)]))))]);
  if (signature === chatSignature) return;
  const chat = $('chat');
  const nearBottom = chat.scrollHeight - chat.scrollTop - chat.clientHeight < 160;
  const playing = [...document.querySelectorAll('#footage-content video, #final-film video')].some(video => !video.paused);
  if (playing && !idle.has(status ?? 'kitchen_ready')) return;   // 正在看毛片時不打斷，下一輪再更新
  chatSignature = signature;
  const arrival = JSON.stringify([tableId, directorTurns.length, directorTurns.at(-1)?.content,
    storyboard?.current?.version, storyboard?.current?.outline ? storyboard.state : '', pendingOrder?.menu,
    job?.id, job?.status, job?.retake?.status, job?.retake?.takes, job?.current_master]);
  const showArrival = arrival !== lastStudioArrival;
  lastStudioArrival = arrival;
  const scrollTop = chat.scrollTop;
  const expanded = new Set([...$('messages').querySelectorAll('details[open][data-studio-detail]')]
    .map(row => row.dataset.studioDetail));
  const previews = [];
  const finalFilm = [];
  $('messages').replaceChildren(...buildMessages(previews, finalFilm));
  for (const row of $('messages').querySelectorAll('details[data-studio-detail]'))
    row.open = expanded.has(row.dataset.studioDetail);
  const oldFinalHistory = $('final-film-content').querySelector('[data-final-history]');
  const nextFinalHistory = finalFilm.find(node => node.dataset.finalHistory);
  if (nextFinalHistory && nextFinalHistory.dataset.finalHistory === oldFinalHistory?.dataset.finalHistory) {
    nextFinalHistory.open = oldFinalHistory.open;
  }
  $('final-film-content').replaceChildren(...finalFilm);
  if (!finalFilm.length) showFinalFilm(false);
  $('open-final-film').hidden = finalFilm.length === 0;
  $('open-final-film').textContent = job?.video ? '最終影片' : job?.kitchen?.serving ? '成片進度' : '上菜合成';
  const openRetakes = new Set([...$('footage-clips').querySelectorAll('details[open][data-clip-retake]')].map(d => d.dataset.clipRetake));
  $('footage-clips').replaceChildren(...(previews.length ? previews : [para('這桌還沒有毛片。')]));
  $('footage-clips').querySelectorAll('details[data-clip-retake]').forEach(d => { d.open = openRetakes.has(d.dataset.clipRetake); });
  $('open-footage').textContent = '毛片';
  renderFootageFooter();
  if (nearBottom) jumpLatest();
  else {
    chat.scrollTop = scrollTop;
    if (showArrival) $('jump-latest').hidden = false;
  }
}
function renderTray() {
  const dishes = job?.kitchen?.dishes ?? [];
  const available = dishes.flatMap((dish, d) => {
    const v = dish.selected ?? dish.attempts.findLastIndex(attempt =>
      attempt.clips.some(i => previewable(job.segments[i])));
    return v < 0 ? [] : [{d, v}];
  });
  $('tray-dishes').replaceChildren(...available.map(({d, v}) => {
    const [icon, name] = dishTitle(d);
    return el('button', {className: 'tray-dish', text: icon, attrs: {type: 'button', 'aria-label': `第 ${d + 1} 道 ${name}，跳到試菜預覽`},
      onClick: () => {
        showFootage(true);
        $(`dish-preview-${d}-${v}`)?.scrollIntoView({behavior: 'smooth', block: 'start'});
      }});
  }));
  $('tray-empty').hidden = available.length > 0;
}
function renderComfyProgress(status, segment) {
  const panel = $('comfy-progress');
  panel.hidden = !['planning_story', 'casting', 'running', 'retaking'].includes(status);
  if (panel.hidden) return;
  const task = job.comfy_progress;
  const writing = task?.node === 'TextGenerate';
  const sampling = ['SamplerCustomAdvanced', 'KSampler', 'KSamplerAdvanced'].includes(task?.node);
  const measured = task?.state === 'running' && (writing || sampling) && Number.isInteger(task.value) &&
    Number.isInteger(task.max) && task.max > 0 && task.value >= 0 && task.value <= task.max;
  const writer = job.request?.teppan_h3_27b ? '27B' : '9B';
  let label = status === 'planning_story' ? writer + ' 規劃菜單' : status === 'casting' ? 'H3 拍定裝照'
    : segment?.status === 'rewriting' ? writer + ' 撰寫分鏡' : status === 'retaking' ? 'H3 重炒' : 'H3 影片生成';
  if (task?.state === 'queued') label += ' · 排隊中';
  else if (task?.state === 'finished') label = '正在整理生成結果';
  else if (task?.state === 'failed') label = 'ComfyUI 回報錯誤';
  else if (task?.state === 'interrupted') label = 'ComfyUI 已中斷';
  else if (sampling) label = 'H3 影片採樣';
  else if (/VAEDecode/i.test(task?.node ?? '')) label = 'H3 解碼影片';
  if (measured) label += ' · ' + task.value + ' / ' + task.max + (writing ? ' tokens' : ' 步');
  if (measured && sampling && task.value < task.max && Number.isFinite(task.seconds_per_unit) && task.seconds_per_unit > 0) {
    label += ' · 約 ' + Math.ceil((task.max - task.value) * task.seconds_per_unit) + ' 秒';
  }
  if (status === 'retaking') {
    const ids = job.retake?.indices ?? [];
    const target = Number.isInteger(job.retake?.current) ? job.retake.current : ids[0];
    const name = Number.isInteger(target) ? '第 ' + clipNumber(target) + ' 段' : '片段';
    const take = job.segments?.[target]?.takes?.find(row => row.id === job.retake?.takes?.[String(target)]);
    label = take?.status === 'rewriting' || writing ? '正在重配' + name + '提示詞'
      : (task?.state === 'queued' || take?.status === 'waiting') ? name + '補拍排隊中'
      : task?.state === 'finished' ? '正在整理' + name + '補拍結果'
      : task?.state === 'failed' || task?.state === 'interrupted' ? name + '補拍中斷'
      : '正在補拍' + name;
    if (measured && sampling) label += ' · ' + task.value + ' / ' + task.max + ' 步';
  }
  if ($('comfy-stage').textContent !== label) $('comfy-stage').textContent = label;
  const bar = $('comfy-count');
  bar.hidden = !measured;
  if (measured) { bar.max = task.max; bar.value = task.value; }
}
function hasProductionProgress(status) {
  return ['planning_story','preparing_h3','casting','running','retaking','assembling','upscaling_1080p'].includes(status);
}
$('production-toggle').onclick = () => {
  const counter = $('counter');
  const expanded = counter.dataset.mobileProgressOpen !== 'true';
  counter.dataset.mobileProgressOpen = String(expanded);
  $('production-toggle').setAttribute('aria-expanded', String(expanded));
};
function renderProductionSummary(status, base, done, total) {
  const counter = $('counter'), toggle = $('production-toggle');
  const active = hasProductionProgress(status);
  counter.dataset.productionActive = String(active);
  toggle.hidden = !active;
  if (!active) {
    counter.dataset.mobileProgressOpen = 'false';
    toggle.setAttribute('aria-expanded', 'false');
    return;
  }
  const task = job?.comfy_progress;
  let line = status === 'preparing_h3' ? storyboardPrepMeter()?.label ?? '27B 備稿中' : base;
  if (status === 'running' && total) {
    line = '生成中 · ' + done + '/' + total + ' 段';
    if (task?.state === 'running' && ['SamplerCustomAdvanced','KSampler','KSamplerAdvanced'].includes(task.node) &&
        Number.isFinite(task.seconds_per_unit) && task.seconds_per_unit > 0 &&
        Number.isInteger(task.max) && Number.isInteger(task.value) && task.max > task.value) {
      line += ' · 本段約 ' + Math.ceil((task.max - task.value) * task.seconds_per_unit) + ' 秒';
    }
  } else if (status === 'retaking' && !$('comfy-progress').hidden) line = $('comfy-stage').textContent;
  if ($('production-summary').textContent !== line) $('production-summary').textContent = line;
}
function render() {
  const status = job?.status;
  const working = pending || restoring || (Boolean(status) && !idle.has(status));
  const dish = latestDish();
  const clips = dish?.attempts.at(-1).clips ?? [];
  const count = clips.filter(index => job.segments[index]?.status === 'done').length;
  const segment = job?.segments?.[job.current - 1];
  const rewriting = segment?.status === 'rewriting';
  $('counter').dataset.phase = status === 'running' && !rewriting ? 'cooking' :
    status === 'upscaling_1080p' ? 'finishing' : status === 'assembling' ? 'serving' : working ? 'planning' : 'idle';
  $('project-title').hidden = !job;
  $('project-title').textContent = job?.title ?? '';
  const messages = {
    planning_story: '蕉彌正在讀菜單…', running: (rewriting ? '備料中 · ' : '炒菜中 · ') + count + ' / ' + clips.length + ' 段',
    kitchen_ready: dish?.selected !== undefined ? '可以點下一道或上菜' : '炒好了，等你試菜',
    assembling: '上菜中・合成影片', upscaling_1080p: '升頻 2K 中', done: '上菜完成',
    retaking: '重炒中',
    error: '製作暫停', cancelled: '已停爐', interrupted: '製作中斷'
  };
  $('status').hidden = status === 'retaking';
  $('status').textContent = messages[status] || (working ? '準備鐵板中…' : '鐵板就位');
  $('progress').hidden = status !== 'running' || !clips.length;
  $('progress').max = clips.length || 1;
  $('progress').value = count;
  renderComfyProgress(status, segment);
  renderProductionSummary(status, $('status').textContent, count, clips.length);

  const orderable = nativeMode ? (!job || job.request?.teppan_rough_cue) && canOrder() : canChat() || (canOrder() && !(pendingOrder && !pendingOrder.hung));
  $('menu').disabled = !orderable;
  $('cook').disabled = !orderable || (!directorKnown && !nativeMode);
  $('cook').setAttribute('aria-label', nativeMode ? '檢查提示詞' : '送出訊息');
  $('menu').placeholder = !job ? '跟蕉彌說你想拍什麼…輸入 @ 選圖'
    : status === 'done' ? '這桌已上菜，按右上「新開一桌」再點'
    : !canOrder() ? '蕉彌忙著，等這道炒完…'
    : nextAction() === 'repeat' ? '要改整道？在這裡說。只改一段？去「毛片」按「補拍這段」。'
    : '下一道想拍什麼？（換角：＋放圖，打「取代@圖片N」）';
  if (nativeMode && !job) $('menu').placeholder = '寫下想拍的動作，或貼 ACT 逐鏡稿／H3 六欄';
  renderNativeMode();
  if ($('menu').disabled) closeMenuMention();
  $('add-image').hidden = Boolean(job) && !canOrder();
  $('add-image').setAttribute('aria-label', '加入參考圖');
  $('stop').hidden = !job || idle.has(status);
  $('stop').disabled = pending;
  $('new-project').hidden = (!job && !tableId) || working;
  renderRestart();
  updateHistoryControls();
  $('profile').textContent = profileText();
  $('resolution-cap').textContent = '蕉彌建議：每段最多 ' + recommendedCap(job ? requestResolution(job.request) : $('resolution').value) + ' 秒。';
  $('sheet-settings').classList.toggle('locked', Boolean(job));
  $('settings-locked').hidden = !job;
  const sharedEditable = Boolean(job) && canOrder() && !job.kitchen?.serving;
  $('shared').disabled = Boolean(job) && !sharedEditable;
  $('shared-save-row').hidden = !sharedEditable;
  if (job && !sharedDirty) {
    $('shared').value = job.shared_setup ? job.shared_setup.replace(/<Picture\s+(\d+)>/g, '@圖片$1')
      : (job.request?.kitchen_shared_setup ?? '');
  }
  renderReferences();
  renderPresets();
  renderChat();
  renderStoryboard();
  renderReviewBadges();
  renderDirectorMeter();
}

/* ---------- 動作 ---------- */
function editMenu(attempt) {
  $('menu').value = attempt.menu;
  // Keep the per-ACT selection; old take duration is a full-film value.
  syncPills();
  autoGrow();
  scheduleEstimate();
  render();
  $('menu').focus();
}
async function placeOrder(menu, seconds = dishSeconds(), studioTurn = null) {
  pendingOrder = {menu, seconds, action: nextAction(), hung: false, estimate: '', studioTurn, jobId: job?.id ?? null};
  savePending();
  clearTimeout(estimateTimer);
  estimateSerial++;
  $('menu').value = '';
  $('estimate').hidden = true;
  autoGrow();
  render();
  try {
    const result = await post('film/kitchen/estimate', {menu, segment_seconds: estimateCap()}, '蕉彌估價');
    if (pendingOrder?.menu === menu) {
      pendingOrder.estimate = describeEstimate(result, pendingOrder.seconds);
      savePending();
    }
  } catch (error) {
    if (pendingOrder?.menu === menu) pendingOrder.estimate = '老闆，我估不出來（' + error.message + '），可以直接開炒。';
  }
  render();
}
async function cookPending() {
  if (!pendingOrder || !canOrder()) return;
  const order = pendingOrder;
  if (order.jobId && job?.id !== order.jobId) return showFeedback('這份稿是另一桌的，請切回原本的對話。');
  if (!job) {
    if (nativeMode) return showFeedback('手動全咒請用下方「開拍」。');
    if (!directorEnabled) return showFeedback('蕉彌 27B 尚未連線，稿件已保留，也可以切換手動全咒。');
    return handoffDraft(order.menu, order.seconds);
  }
  if (order.retake && nextAction() !== 'repeat') return showFeedback('原版已經採用，這份稿沒有拿去續拍。');
  if (order.continuation && !await adoptForContinuity(order.continuation, order)) return;
  const action = nextAction();
  if (order.continuation && action !== 'append') return showFeedback('上一段毛片尚未採用，沒有送出續拍。');
  const ok = await perform(action, {menu: order.menu, seconds: order.seconds});
  if (ok) {
    pendingOrder = null;
    savePending();
    saveTable();
    render();
  }
}
async function perform(action, fields = {}) {
  if (pending || restoring) return false;
  pending = true;
  showFeedback('');
  render();
  try {
    let updated;
    if (action === 'start') {
      const request = await firstRequest(fields.menu, fields.seconds);
      showFeedback('正在送出第一道菜…');
      updated = await post('film/kitchen/start', request, '送出第一道菜');
    } else if (action === 'repeat' && job.request?.teppan_rough_cue) {
      updated = await storyboardPost('native', {id: job.id, action, ...fields}, '手動重拍');
    } else if (['stop', 'resume'].includes(action)) {
      updated = await post('mv/' + action, {id: job.id});
    } else {
      updated = await post('film/kitchen/' + action, {id: job.id, ...fields});
    }
    if (action === 'repeat') {
      clearTimeout(reactionTimer);
      $('counter').classList.add('is-surprised');
      reactionTimer = setTimeout(() => $('counter').classList.remove('is-surprised'), 820);
    }
    const id = action === 'start' ? updated.id : job.id;
    if (updated.kitchen) {
      job = updated;
      localStorage.setItem(storageKey, id);
    }
    showFeedback(action === 'stop' ? updated.message : '');
    await sync(id);
    $('chat').scrollTop = $('chat').scrollHeight;
    return true;
  } catch (error) {
    showFeedback(error.message);
    return false;
  } finally {
    pending = false;
    render();
  }
}
async function firstRequest(menu, seconds) {
  const shared = $('shared').value.trim();
  const prompt = [shared, menu].filter(Boolean).join('\n\n');
  if (Array.from(prompt).length > 30000) throw Error('共同設定和菜單合計最多 30000 字。');
  const slots = await uploadSlots(showFeedback);
  slots.push(null);
  const aspect = $('aspect').value, resolution = Number($('resolution').value);
  return {
    project_name: $('name').value.trim(), prompt, image_slots: slots,
    kitchen_menu: menu, kitchen_shared_setup: shared,
    max_seconds: seconds, duration_preference: 'selector',
    segment_seconds: selectedSegmentSeconds() ?? recommendedCap(resolution),
    ...(selectedSegmentSeconds() ? {fixed_segment_seconds: selectedSegmentSeconds()} : {}), mode: $('mode').value === 'chain5' ? 'chain5' : 'chain', sound_mode: $('sound').value, aspect,
    width: renderWidth(aspect, resolution),
    sampling_steps: Number($('steps').value),
    auto_cast_frames: $('cast-frames').checked, cast_fitting: $('cast-fitting').checked,
    kitchen_attention: true, sparse_attention: false, motion_lora: false
  };
}
// 把還沒上傳的圖送到電腦的素材庫，回傳 8 格圖片編號（空格為 null）。上傳過的會記住編號，不重傳。
async function uploadSlots(report) {
  const ids = [];
  for (let index = 0; index < SLOT_COUNT; index++) {
    const item = localSlots[index];
    if (!item) { ids.push(null); continue; }
    if (!item.id) {
      const reference = '@圖片' + (index + 1);
      const stage = '上傳 ' + reference;
      report('正在' + stage + '…');
      if (item.file.size > 256 * 1024 * 1024) throw Error(reference + ' 超過單檔上限 256 MiB。');
      let bytes;
      try { bytes = await item.file.arrayBuffer(); } catch { throw Error('無法讀取 ' + reference + '，請重新選擇圖片。'); }
      if (!bytes.byteLength) throw Error(reference + ' 是空檔案，請重新選擇圖片。');
      const asset = await api('api/upload', {
        method: 'POST', headers: {'X-Filename': encodeURIComponent(item.file.name)}, body: bytes
      }, stage);
      if (!asset?.id) throw Error(stage + '失敗：伺服器未回傳圖片編號。');
      item.id = asset.id;
    }
    ids.push(item.id);
  }
  report('');
  return ids;
}

/* ---------- 共同設定組合 ---------- */
function presetFeedback(message) {
  $('preset-feedback').textContent = message || '';
}
async function fetchPresets() {
  try {
    presets = await api('api/film/kitchen/presets', undefined, '讀取組合');
  } catch (error) {
    presetFeedback(error.message);
  }
  renderPresets();
}
function renderPresets() {
  const list = $('preset-list');
  list.replaceChildren(...presets.map(preset => {
    const count = (preset.slots || []).filter(Boolean).length;
    const load = el('button', {className: 'preset-load', attrs: {type: 'button'}}, [
      document.createTextNode(preset.name),
      el('small', {text: `${count} 張圖` + (preset.missing?.length ? `・缺圖片${preset.missing.join('、')}` : '')})
    ]);
    load.disabled = Boolean(job);
    load.onclick = () => loadPreset(preset);
    const remove = el('button', {className: 'preset-delete', text: '✕', attrs: {type: 'button', 'aria-label': `刪除組合「${preset.name}」`}});
    remove.onclick = async () => {
      if (!remove.classList.contains('confirm')) {
        remove.classList.add('confirm');
        remove.textContent = '確定刪除？';
        setTimeout(() => { remove.classList.remove('confirm'); remove.textContent = '✕'; }, 3000);
        return;
      }
      try {
        presets = await post('film/kitchen/preset_delete', {id: preset.id}, '刪除組合');
        presetFeedback(`已刪除「${preset.name}」。`);
      } catch (error) {
        presetFeedback(error.message);
      }
      renderPresets();
    };
    return el('div', {className: 'preset' + (preset.name === activePreset ? ' active' : '')}, [load, remove]);
  }));
  $('preset-empty').hidden = presets.length > 0;
  updateSaveLabel();
}
function updateSaveLabel() {
  const name = $('preset-name').value.trim();
  const existing = presets.some(preset => preset.name === name);
  $('save-preset').textContent = existing ? `更新「${name}」` : '存成新組合';
}
function loadPreset(preset) {
  if (job) return;
  clearSlots();
  const missing = new Set(preset.missing || []);
  localSlots = (preset.slots || []).slice(0, SLOT_COUNT).map((id, index) => id && !missing.has(index + 1)
    ? {id, src: 'api/film/kitchen/asset?id=' + encodeURIComponent(id), name: `${preset.name} 圖片${index + 1}`} : null);
  while (localSlots.length < SLOT_COUNT) localSlots.push(null);
  $('shared').value = preset.shared || '';
  $('preset-name').value = preset.name;
  activePreset = preset.name;
  presetFeedback(`已載入「${preset.name}」` + (missing.size ? `，但圖片${[...missing].join('、')} 已不在素材庫，請補上。` : '。可以按 ＋ 補這次的客人。'));
  renderPresets();
  render();
}
async function savePreset() {
  const name = $('preset-name').value.trim();
  if (!name) {
    presetFeedback('先幫這個組合取個名字。');
    $('preset-name').focus();
    return;
  }
  $('save-preset').disabled = true;
  try {
    const slots = job ? (job.request?.image_slots ?? job.request?.image_assets ?? []).slice(0, SLOT_COUNT)
      : await uploadSlots(presetFeedback);
    while (slots.length < SLOT_COUNT) slots.push(null);
    const shared = job ? $('shared').value : $('shared').value;
    const replacing = presets.some(preset => preset.name === name);
    presets = await post('film/kitchen/preset_save', {name, shared, slots}, '儲存組合');
    activePreset = name;
    presetFeedback(replacing ? `已更新組合「${name}」。` : `已存成組合「${name}」，下次新開一桌就能載入。`);
  } catch (error) {
    presetFeedback(error.message);
  } finally {
    $('save-preset').disabled = false;
    renderPresets();
  }
}
$('save-preset').onclick = savePreset;
$('preset-name').addEventListener('input', updateSaveLabel);
$('preset-name').addEventListener('keydown', event => {
  if (event.key === 'Enter' && !event.isComposing) { event.preventDefault(); savePreset(); }
});

// 單段升 2K 時狀態仍是已上菜，但要繼續輪詢到升完。
function stillCooking(state) {
  return !idle.has(state.status) || state.clip_upscale?.status === 'running';
}
function setCurrentJob(id, result) {
  if (!result?.kitchen) throw Error('這個專案不屬於蕉彌鐵板燒。');
  if (hasProductionProgress(result.status) && (job?.id !== id || !hasProductionProgress(job?.status))) {
    showFeedback('');
  }
  job = result;
  localStorage.setItem(storageKey, id);
  if (stillCooking(result)) timer = setTimeout(() => sync(id), 1600);
}
async function sync(id) {
  const epoch = viewEpoch;
  clearTimeout(timer);
  try {
    const result = await api('api/mv/status?id=' + encodeURIComponent(id));
    if (epoch !== viewEpoch) return;
    setCurrentJob(id, result);
  } catch (error) {
    showFeedback(error.message);
    if (epoch === viewEpoch && job?.id === id && stillCooking(job)) timer = setTimeout(() => sync(id), 5000);
  } finally {
    if (epoch === viewEpoch) { restoring = false; render(); }
  }
}
async function projects() {
  try {
    projectRows = await api('api/film/kitchen/projects');
    historyLoadError = '';
  } catch {
    historyLoadError = '連不上電腦；此裝置已保存的對話還在。';
  }
  renderProjectOptions();
  render();
}

function directorOrderSeconds(message) {
  const m = message.match(/(?:拍|改(?:成|為)?|做(?:成)?|片長(?:要|為|是)?|給我)\s*(\d+(?:\.\d+)?)\s*秒/);
  const value = Number(m?.[1]);
  return value >= 5 && value <= 300 ? value : null;
}
function storyboardPost(endpoint, data, title) {
  return api('api/film/kitchen/' + endpoint, {
    method: 'POST',
    headers: {'Content-Type': 'application/json', 'X-Banana-Control': 'teppan-chat'},
    body: JSON.stringify(data)
  }, title);
}
const reviewSeenKey = 'banana_teppan_review_seen_v1';
let reviewSeen = {};
try { reviewSeen = JSON.parse(localStorage.getItem(reviewSeenKey) || '{}') ?? {}; } catch { /* clean device */ }
function reviewFingerprint(value) {
  let hash = 2166136261;
  for (const c of JSON.stringify(value)) hash = Math.imul(hash ^ c.codePointAt(0), 16777619);
  return (hash >>> 0).toString(36);
}
function reviewReceipt(kind) {
  if (kind === 'footage') {
    const clips = (job?.segments ?? []).filter(previewable).map(seg => [
      seg.index, seg.preview, (seg.takes ?? []).filter(t => t.status === 'ready').map(t => t.id)
    ]);
    if (!job || (!clips.length && !job.video)) return null;
    return ['footage:' + job.id, reviewFingerprint([clips, job.current_master, job.video])];
  }
  const plan = storyboard?.current;
  const archive = storyboardDraftArchive();
  if (!plan?.outline && !archive.length) return null;
  const scope = tableId || job?.id;
  return scope ? ['storyboard:' + scope,
    reviewFingerprint([plan?.version, plan?.acts?.length, Boolean(plan?.outline), archive])] : null;
}
function renderReviewBadges(mark = '') {
  for (const kind of ['footage', 'storyboard']) {
    const button = $('open-' + kind);
    const receipt = reviewReceipt(kind);
    if (receipt && mark === kind) {
      const [scope, value] = receipt;
      delete reviewSeen[scope];
      reviewSeen[scope] = value;
      try {
        reviewSeen = Object.fromEntries(Object.entries(reviewSeen).slice(-160));
        localStorage.setItem(reviewSeenKey, JSON.stringify(reviewSeen));
      } catch { /* continue to clear it for this open page */ }
    }
    const unread = Boolean(receipt && reviewSeen[receipt[0]] !== receipt[1]);
    button.dataset.unread = String(unread);
    if (unread) button.setAttribute('aria-label', (kind === 'footage' ? '毛片' : '分鏡') + '，有新內容');
    else button.removeAttribute('aria-label');
  }
}
function showStoryboard(open) {
  if (open) { showFootage(false); showFinalFilm(false); }
  $('storyboard').hidden = !open;
  $('open-storyboard').setAttribute('aria-expanded', String(open));
  if (open) { renderStoryboard(); renderReviewBadges('storyboard'); }
}
function importedPrepView() {
  const plan = storyboard?.current;
  if (job || !plan?.imported_script) return null;
  const stage = storyboard.simulation;
  const total = plan.windows.length;
  if (!total || (!plan.preview_job_id && !storyboard.test_error)) return null;
  const done = Math.min(total, stage?.prep?.completed ?? 0);
  const latest = (stage?.acts ?? []).findLastIndex(act => Boolean(act?.prompt));
  const current = stage?.prep?.current_act;
  const act = Number.isInteger(current) && current >= 1 && current <= total ? current : null;
  const tally = done + '/' + total;
  if (stage?.status === 'simulation_ready') return {tone: 'ready', latest, act: null,
    label: '六欄已備好 ' + tally + ' 段 · 尚未開拍'};
  if (storyboard.test_error || ['error', 'interrupted', 'cancelled'].includes(stage?.status))
    return {tone:'error', latest, act,
      label:(act ? 'ACT ' + prepActNumber(act) + ' 備稿未完成' : '備稿未完成') + ' · 已備 ' + tally + ' 段'};
  return {tone:'active', latest, act,
    label:(act ? '蕉彌正在轉譯 ACT ' + prepActNumber(act) + ' 的 H3 六欄' : '蕉彌正在準備 27B 備稿') +
      ' · 已備 ' + tally + ' 段 · 未開拍'};
}
function prepActNumber(i) { return String(i).padStart(2, '0'); }
function renderImportedPrepActivity() {
  const prep = importedPrepView();
  const box = $('prep-activity'), text = $('prep-activity-text'), button = $('prep-view-act');
  const chat = $('chat');
  const nearBottom = chat.scrollHeight - chat.scrollTop - chat.clientHeight < 160;
  const resume = $('prep-resume');
  box.hidden = !prep;
  resume.hidden = prep?.tone !== 'error';
  resume.disabled = pending;
  if (!prep) return;
  if (!resume.hidden) resume.textContent = resumePrepLabel(storyboard.simulation, storyboard.current.windows.length);
  box.dataset.phase = prep.tone;
  if (text.textContent !== prep.label) text.textContent = prep.label;
  const label = prep.latest >= 0 ? '看 ACT ' + prepActNumber(prep.latest + 1) + ' 六欄'
    : prep.act ? '看 ACT ' + prepActNumber(prep.act) + ' 原稿' : '看分鏡';
  if (button.textContent !== label) button.textContent = label;
  if (nearBottom) chat.scrollTop = chat.scrollHeight;
}
function resumePrepLabel(stage, total) {
  const next = Number(stage?.prep?.completed ?? 0) + 1;
  return stage?.prep?.completed > 0 && next <= total ? '從 ACT ' + prepActNumber(next) + ' 繼續備稿' : '繼續備稿';
}
$('prep-resume').onclick = () => {
  const plan = storyboard?.current;
  if (importedPrepView()?.tone !== 'error' || !plan || job || pending) return;
  void storyboardAction('preview_h3', {version:plan.version});
};
$('prep-view-act').onclick = () => {
  const prep = importedPrepView();
  if (!prep) return;
  storyboardShowVersion = null;
  showStoryboard(true);
  const index = prep.latest >= 0 ? prep.latest : (prep.act ?? 1) - 1;
  const row = $('storyboard-content').querySelector('[data-act="' + index + '"]');
  if (!row) return;
  row.open = true;
  const h3 = row.querySelector('[data-h3-preview]');
  if (h3 && prep.latest >= 0) h3.open = true;
  (h3 ?? row).scrollIntoView({block:'nearest'});
};
function renderStoryboard() {
  const button = $('open-storyboard');
  button.hidden = !directorEnabled;
  const current = storyboard?.current;
  button.textContent = current ? `分鏡 ${current.acts.length}/${current.windows.length}` : '分鏡';
  if ($('storyboard').hidden) return;
  const view = current && [current, ...storyboard.history].find(p => p.version === storyboardShowVersion) || current;
  const preview = view?.version === current?.version ? storyboard?.simulation : null;
  const previewBusy = view?.preview_job_id && ['planning_story','preparing_h3','running','simulating_render'].includes(preview?.status);
  const canCook = (!nativeMode || view?.imported_script) && !previewBusy &&
    (!view?.imported_script || preview?.status === 'simulation_ready') && canCookStoryboard(view);
  const simulation = view?.version === current?.version ? storyboard?.simulation : null;
  const archive = storyboardDraftArchive();
  const key = JSON.stringify([tableId, storyboard?.state, view, storyboardFocus, !job, canCook, nativeMode, $('resolution').value, $('seconds').value,
    simulation, storyboard?.test_error, archive, job?.segments?.map(seg => seg.prompt)]);
  if (key === storyboardKey) return;
  storyboardKey = key;
  const pane = $('storyboard-content');
  const expanded = new Set([...pane.querySelectorAll('details[open]')].map(row => row.dataset.act));
  const expandedH3 = new Set([...pane.querySelectorAll('[data-h3-preview][open]')].map(row => row.dataset.h3Preview));
  const previousDrafts = new Set([...pane.querySelectorAll('[data-draft-entry][open]')].map(row => row.dataset.draftEntry));
  pane.replaceChildren();
  if (archive.length) {
    const archiveBox = el('section', {className: 'storyboard-archive', attrs: {'aria-label': '菜單與分鏡稿'}}, [
      el('h3', {text: '菜單與分鏡稿'})
    ]);
    for (const [id, title, draft] of [...archive].reverse()) {
      const detail = el('details', {attrs: {'data-draft-entry': id}}, [
        el('summary', {text: title}), el('pre', {text: draft}),
        btn('複製', async () => {
          try { await navigator.clipboard.writeText(draft); } catch { showFeedback('無法自動複製，可直接選取上方文字。'); }
        })
      ]);
      detail.open = previousDrafts.has(id);
      archiveBox.append(detail);
    }
    pane.append(archiveBox);
  }
  const open = index => expanded.has(String(index));
  if (!view) {
    const clips = job?.segments ?? [];
    if (!clips.length) {
      pane.append(para(nativeMode ? '手動全咒不會自動寫分鏡。請在下方貼完整提示詞；要請蕉彌寫分鏡，先切回「蕉彌導演」。' : '這桌還沒有分鏡。先跟蕉彌說你想拍什麼。'));
      return;
    }
    for (const [index, clip] of clips.entries()) {
      const row = el('details');
      const prompt = clip.prompt;
      row.append(el('summary', {text: '第 ' + (index + 1) + ' 段｜' + (clip.seconds ?? '—') + ' 秒'}));
      row.append(para(clip.director_plan?.event || clip.brief || '尚無分鏡內容。'));
      if (prompt) row.append(para(prompt), btn('複製 H3 提示詞', () => navigator.clipboard.writeText(prompt)));
      pane.append(row);
    }
    return;
  }
  const spec = view.settings;
  const resolution = requestResolution(spec);
  const slots = spec.image_slots.flatMap((item, i) => item ? ['@圖片' + (i + 1)] : []);
  pane.append(para(`${spec.max_seconds} 秒 · 每段最多 ${spec.segment_seconds} 秒 · ${spec.aspect} · ${resolution}P · ${spec.sampling_steps}步 · ${view.version.slice(0, 6)}`, 'meta'));
  if (slots.length) pane.append(para(slots.join('、'), 'meta'));
  const importedPrep = view === current ? importedPrepView() : null;
  if (view.imported_script && view === current && !job) {
    if (previewBusy) pane.append(para(importedPrep?.label ?? '27B 備稿中，還沒送 H3。', 'meta'));
    else if (preview?.status === 'simulation_ready') pane.append(para('H3 六欄已備好，尚未開拍。', 'meta'));
    else if (preview?.error || storyboard?.test_error || ['error','cancelled','interrupted'].includes(preview?.status)) {
      pane.append(para(preview?.error || storyboard?.test_error || '備稿已中斷，原稿保留。'));
      pane.append(btn(resumePrepLabel(preview, view.windows.length), () => storyboardAction('preview_h3', {version:view.version}), true));
    } else pane.append(para('等蕉彌自動備稿，不會開拍。', 'meta'));
  }
  if (view.prompt_test) {
    const prep = simulation?.prep;
    const total = view.windows.length;
    const simText = simulation?.status === 'simulation_ready' ? '模擬製片完成' :
      simulation?.status === 'error' ? 'ACT ' + (prep?.current_act ?? '–') + ' 備稿未通過' :
      simulation?.status === 'interrupted' ? '模擬中斷' :
      storyboard?.state === 'writing' ? '分鏡 ' + view.acts.length + '/' + total :
      '27B H3 稿 ' + (prep?.completed ?? 0) + '/' + total;
    pane.append(para('試寫不開拍 · ' + simText + ' · 不提交 H3，不產生影片或末幀', 'meta'));
    if (simulation?.error || storyboard?.test_error) pane.append(para(simulation?.error || storyboard.test_error));
    if (!nativeMode && view === current && storyboard.state === 'ready' &&
        (!simulation || ['error','cancelled','interrupted'].includes(simulation.status))) {
      pane.append(btn(resumePrepLabel(simulation, view.windows.length), () => storyboardAction('simulate', {version: view.version}), true));
    }
  }
  if (view.outline) {
    const outline = el('details', {attrs: {'data-act': 'outline'}}, [
      el('summary', {text: '全片大綱'}), para(view.outline)
    ]);
    outline.open = open('outline');
    pane.append(outline);
  }
  if (canCook) pane.append(el('div', {className: 'actions'}, [
    btn('這版開炒', () => cookStoryboard(view.version), true)
  ]));
  if (storyboard.history.length) {
    const versions = el('select', {attrs: {'aria-label': '分鏡版本'}});
    [current, ...storyboard.history.slice().reverse()].forEach((v, i) =>
      versions.add(new Option(i ? '舊版 ' + v.version.slice(0, 6) : '目前版 ' + v.version.slice(0, 6), v.version)));
    versions.value = view.version;
    versions.onchange = () => { storyboardShowVersion = versions.value; renderStoryboard(); };
    pane.append(versions);
  }
  const time = n => String(Math.floor(n / 60)).padStart(2, '0') + ':' + String(n % 60).padStart(2, '0');
  view.windows.forEach((window, i) => {
    const act = view.acts[i];
    const label = 'ACT ' + String(i + 1).padStart(2, '0') + '｜' + time(window.start) + '–' + time(window.end);
    const row = el('details', {attrs: {'data-act': i}});
    row.open = open(i);
    const summary = el('summary', {text: label + '｜' + (act?.title ?? view.beats?.[i] ?? '待寫')});
    const trial = simulation?.acts?.[i];
    if (importedPrep) {
      const state = trial?.prompt ? 'ready' : importedPrep.act === i + 1 ? importedPrep.tone : 'waiting';
      const label = {ready:'六欄可看', active:'轉譯中', error:'未完成', waiting:'待備稿'}[state];
      if (label) {
        row.dataset.prepState = state;
        summary.append(el('span', {text:' · ' + label, className:'prep-act-state'}));
      }
    }
    row.append(summary);
    if (act) {
      const editable = !nativeMode && view === current && storyboard.state === 'ready' && !job;
      if (editable) row.append(btn('在聊天修改本段', () => focusStoryboard(i, null)));
      act.shots.forEach((shot, index) => {
        row.append(para(`鏡頭 ${index + 1}｜${shot.action}\n運鏡：${shot.camera}\n切點：${shot.cut}`));
        if (editable) row.append(btn('修改第 ' + (index + 1) + ' 鏡', () => focusStoryboard(i, index)));
      });
      row.append(para('段尾接續：' + act.ending));
      if (act.continuity) {
        const field = (label, items) => para(label + '：' + (Object.values(items ?? {}).join('\n') || '無'));
        row.append(el('details', {}, [el('summary', {text: '場記筆記本'}),
          field('開場', act.continuity.start), field('本段變更', act.continuity.changes),
          field('段尾交接', act.continuity.end)]));
      }
      if (trial?.render && view.prompt_test) row.append(para('模擬出片' + (trial.render.previous_act ?
        '｜模擬承接 ACT ' + trial.render.previous_act + '；沒有實際末幀' : '｜沒有影片'), 'meta'));
      const prompt = trial?.prompt ?? (view.job_id === job?.id ? job?.segments?.[i]?.prompt : '');
      if (prompt) {
        const detail = el('details', {attrs:{'data-h3-preview': i}}, [el('summary', {text: 'H3 六欄提示詞'}), para(prompt),
          btn('複製提示詞', () => navigator.clipboard.writeText(prompt))]);
        detail.open = expandedH3.has(String(i));
        row.append(detail);
      }
    }
    pane.append(row);
  });
}
function focusStoryboard(act, shot) {
  storyboardFocus = {act, shot};
  showStoryboard(false);
  showFeedback('正在修改 ACT ' + (act + 1) + (shot === null ? '' : ' 第 ' + (shot + 1) + ' 鏡'));
  $('menu').focus();
}
const autoPreviewAttempted = new Set();
async function refreshStoryboard() {
  const id = tableId;
  if (!id || storyboardLoading || !directorEnabled) return;
  storyboardLoading = true;
  try {
    const result = await api('api/film/kitchen/storyboard?table=' + encodeURIComponent(id));
    if (id !== tableId) return;
    storyboard = result;
    render();
    const plan = result?.current;
    if (!job && !pending && !restoring && result?.state === 'ready' && plan?.imported_script &&
        !plan.preview_job_id && !plan.job_id && !result.test_error &&
        !storyboardSettingsChanged() && !autoPreviewAttempted.has(plan.version)) {
      autoPreviewAttempted.add(plan.version);
      await storyboardAction('preview_h3', {version: plan.version});
      return;
    }
    if (storyboardAuto && !job && !pending && !restoring) {
      if (storyboard?.state !== 'writing' && (storyboard?.error || storyboard?.current?.version !== storyboardAuto)) {
        storyboardAuto = null;
      } else if (storyboard?.state === 'outlined') {
        storyboardAuto = null;
        await prepareStoryboard(storyboardAutoMode === 'shoot');
      } else if (storyboard?.state === 'ready') {
        storyboardAuto = null;
        await cookStoryboard();
      }
    }
  } catch { /* Keep the last saved preview during a transient connection failure. */ }
  finally { storyboardLoading = false; }
}
async function storyboardAction(action, data = {}) {
  if (!tableId || pending) return false;
  pending = true;
  render();
  try {
    storyboard = await storyboardPost('storyboard', {action, table: tableId, ...data}, '分鏡');
    render();
    return true;
  } catch (error) {
    showFeedback(error.message);
    return false;
  } finally {
    pending = false;
    render();
  }
}
function storyboardTiming(draft) {
  const windows = [...draft.matchAll(/^[ \t]*【(\d{1,2}):([0-5]\d)[ \t]*[-–—－~～至][ \t]*(\d{1,2}):([0-5]\d)】/gm)];
  if (!windows.length) return null;
  let total = 0, longest = 0;
  for (const window of windows) {
    const start = Number(window[1]) * 60 + Number(window[2]);
    const end = Number(window[3]) * 60 + Number(window[4]);
    if (start !== total || end <= start) return null;
    longest = Math.max(longest, end - start);
    total = end;
  }
  const cap = [5, 6, 10, 15].find(value => value >= longest);
  return cap && total <= 300 ? {total, cap} : null;
}
async function handoffDraft(draft, seconds = dishSeconds(), auto = false) {
  const timing = storyboardTiming(draft);
  if (!job) {
    if (!$('shared').value.trim()) {
      for (const turn of directorTurns) if (turn.role === 'user') applyChatBindings(turn.content);
    }
    applyDraftSetup(draft);
  }
  return startStoryboard(timing?.total ?? (seconds === 'auto' ? 30 : seconds), timing?.cap ?? selectedSegmentSeconds() ?? recommendedCap(), draft, null, auto);
}
async function startStoryboard(total, cap, line = '', spec = null, auto = false) {
  if (job || pending) return;
  if (nativeMode) return showFeedback('要寫分鏡，請先切回「蕉彌導演」。');
  if (!directorEnabled) return showFeedback('蕉彌 27B 尚未連線，內容已保留。');
  const resolution = Number(spec?.resolution ?? $('resolution').value);
  if (cap > recommendedCap(resolution)) return showFeedback(resolution + 'P 每段最多 ' + recommendedCap(resolution) + ' 秒；請調整分段。');
  let source = line || $('menu').value.trim() || pendingOrder?.menu || '';
  if (!source && !directorTurns.length) return showFeedback('先跟蕉彌說想拍什麼。');
  if (!tableId && !directorTurns.length) directorTurns.push({role: 'user', content: source});
  pending = true;
  render();
  let settings;
  try {
    settings = await firstRequest('', total);
    saveTable();
    renderProjectOptions();
  } catch (error) {
    showFeedback(error.message);
    return;
  } finally {
    pending = false;
    render();
  }
  settings.segment_seconds = cap;
  settings.composer_seconds = $('seconds').value;
  if (spec?.fixed_segment_seconds) settings.fixed_segment_seconds = spec.fixed_segment_seconds;
  if (spec) Object.assign(settings, {aspect: spec.aspect,
    width: renderWidth(spec.aspect, spec.resolution),
    sampling_steps: spec.sampling_steps, sound_mode: spec.sound_mode, mode: spec.mode});
  const head = directorSummary ? '【早期摘要與固定約束】\n' + directorSummary : '';
  const tail = source || '';
  const budget = Math.max(0, 12000 - head.length - tail.length - 4);
  const middleLines = [];
  let used = 0;
  for (const t of directorTurns.slice(-10).reverse()) {
    const line = (t.role === 'user' ? '使用者：' : '蕉彌：') + t.content;
    if (used + line.length + 1 > budget) break;
    middleLines.unshift(line);
    used += line.length + 1;
  }
  const story = [head, ...middleLines, tail].filter(Boolean).join('\n');
  const previousAnchor = storyboardAt;
  storyboardAt = directorTurns.length;
  if (await storyboardAction('start', {settings, story, ...(auto === 'simulate' ? {prompt_test: true} : {})})) {
    if (spec) commitShooting(spec);
    storyboardShowVersion = storyboardFocus = null;
    storyboardAutoMode = auto === 'preview' ? 'preview' : 'shoot';
    storyboardAuto = auto && auto !== 'simulate' ? storyboard?.current?.version ?? null : null;
    $('menu').value = '';
    autoGrow();
    saveTable();
    showStoryboard(auto === 'simulate');
    return true;
  } else {
    storyboardAt = previousAnchor;
    render();
  }
}
function storyboardSettingsChanged() {
  if (job || !storyboard?.current) return false;
  const settings = storyboard.current.settings;
  const width = Number($('resolution').value);
  const selectedWidth = renderWidth($('aspect').value, width);
  const images = localSlots.map(item => item ? item.id || '尚未上傳' : null);
  const differs = (key, value) => settings[key] !== undefined && settings[key] !== value;
  return differs('kitchen_shared_setup', $('shared').value.trim()) || differs('aspect', $('aspect').value) ||
    differs('width', selectedWidth) || differs('sampling_steps', Number($('steps').value)) ||
    differs('mode', $('mode').value === 'chain5' ? 'chain5' : 'chain') || differs('sound_mode', $('sound').value) ||
    differs('composer_seconds', $('seconds').value) ||
    (settings.composer_seconds === undefined && dishSeconds() !== 'auto' && differs('max_seconds', dishSeconds())) ||
    differs('auto_cast_frames', $('cast-frames').checked) || differs('cast_fitting', $('cast-fitting').checked) ||
    images.some((image, index) => (settings.image_slots?.[index] ?? null) !== image);
}
async function blockChangedStoryboard() {
  if (!storyboardSettingsChanged()) return false;
  await storyboardAction('stale');
  storyboardAuto = null;
  showFeedback('規格或素材已變更，請重新寫大綱並確認新版。');
  return true;
}
async function prepareStoryboard(auto) {
  if (await blockChangedStoryboard()) return;
  const version = storyboard?.current.version;
  if (await storyboardAction('prepare', {version})) {
    storyboardAutoMode = 'shoot';
    storyboardAuto = auto ? version : null;
  }
}
function canCookStoryboard(plan) {
  return Boolean(plan && plan === storyboard?.current && storyboard.state === 'ready' &&
    !job && !plan.job_id && !plan.prompt_test && plan.windows.length > 0 && plan.windows.length === plan.acts.length &&
    plan.windows.every((_, index) => plan.acts[index]?.shots?.length) && !storyboardSettingsChanged());
}
async function cookStoryboard(version = storyboard?.current?.version) {
  if (!canOrder() || job || storyboard?.state !== 'ready' ||
      version !== storyboard.current.version) return showFeedback('分鏡尚未確認完成，這版不能開炒。');
  if (await blockChangedStoryboard()) return;
  if (storyboard.current.imported_script && storyboard.simulation?.status !== 'simulation_ready')
    return showFeedback('蕉彌還沒備好 H3 六欄，請等備稿完成。');
  if (!canCookStoryboard(storyboard.current)) return showFeedback('分鏡尚未確認完成，這版不能開炒。');
  if (storyboardShowVersion && storyboardShowVersion !== storyboard.current.version)
    return showFeedback('請切回目前版本，再確認開炒。');
  pending = true;
  render();
  try {
    const result = await storyboardPost('storyboard-cook', {table: tableId, version}, '開炒');
    await sync(result.id);
    pendingOrder = null;
    savePending();
    saveTable();
    showFeedback('');
  } catch (error) {
    showFeedback(error.message);
  } finally {
    pending = false;
    render();
  }
}
function showFootage(open) {
  if (open) { showStoryboard(false); showFinalFilm(false); }
  $('footage').hidden = !open;
  $('open-footage').setAttribute('aria-expanded', String(open));
  if (open) renderReviewBadges('footage');
  if (!open) $('footage-content').querySelectorAll('video').forEach(video => video.pause());
}
$('open-footage').onclick = () => showFootage($('footage').hidden);
function showFinalFilm(open) {
  if (open) { showStoryboard(false); showFootage(false); }
  $('final-film').hidden = !open;
  $('open-final-film').setAttribute('aria-expanded', String(open));
  if (!open) $('final-film-content').querySelectorAll('video').forEach(video => video.pause());
}
$('open-final-film').onclick = () => showFinalFilm($('final-film').hidden);
$('close-final-film').onclick = () => showFinalFilm(false);
$('final-film-content').addEventListener('play', event => {
  if (event.target.tagName === 'VIDEO') {
    $('final-film-content').querySelectorAll('video').forEach(video => { if (video !== event.target) video.pause(); });
  }
}, true);
$('close-footage').onclick = () => showFootage(false);
$('open-storyboard').onclick = () => showStoryboard($('storyboard').hidden);
$('close-storyboard').onclick = () => showStoryboard(false);

function applyChatBindings(message) {
  const occupied = new Set(imageReferences().map(ref => ref.slot));
  const lines = $('shared').value.split(/\r?\n/).filter(line => line.trim());
  for (const row of message.matchAll(/^[ \t]*@圖片([1-8])[ \t]*(?:是|=|＝|:|：)[ \t]*([^\r\n，,。；;=＝]{1,32})(?:[ \t]*[=＝][ \t]*(S[1-8]))?[ \t]*$/gim)) {
    const slot = Number(row[1]);
    if (!occupied.has(slot)) continue;
    const prefix = new RegExp('^\\s*@圖片' + slot + '\\s*(?:是|[=＝:：])');
    const old = lines.findIndex(line => prefix.test(line));
    const binding = '@圖片' + slot + '＝' + row[2].trim() + '＝' + (row[3]?.toUpperCase() || 'S' + slot);
    if (old < 0) lines.push(binding);
    else lines[old] = binding;
  }
  for (const row of message.matchAll(/^[ \t]*(S[1-8])(?:[ \t]*聲線)?[ \t]*[=＝:：][ \t]*([^\r\n]{1,48})[ \t]*$/gim)) {
    const role = row[1].toUpperCase();
    const voice = row[2].trim();
    if (!/(?:男聲|女聲|聲線|嗓音|音色|語調|口音)/.test(voice)) continue;
    const prefix = new RegExp('^' + role + '(?:\\s*聲線)?\\s*[=＝:：]', 'i');
    const old = lines.findIndex(line => prefix.test(line.trim()));
    const spec = role + '＝' + voice;
    if (old < 0) lines.push(spec);
    else lines[old] = spec;
  }
  if (lines.length) $('shared').value = lines.join('\n');
}

function applyDraftSetup(draft) {
  const intro = draft.split(/^[ \t]*【\d{1,2}:\d{2}/m)[0];
  const section = intro.match(/^[ \t]*【(?:共同設定|共用設定)】[ \t]*[：:]?[ \t]*\n([\s\S]*)/m);
  const scene = intro.match(/^[ \t]*【場景】[ \t]*[：:][ \t]*(.+)$/m);
  const current = $('shared').value.trim();
  const fromDraft = section?.[1].trim() || (scene ? '場景：' + scene[1].trim() : '');
  if (!current && fromDraft) $('shared').value = fromDraft;
  else if (fromDraft && current.split('\n').every(line => /^(?:@圖片\d+|S[1-8](?:\s*聲線)?)\s*[=＝]/i.test(line))) {
    const other = fromDraft.split('\n').filter(line => !/^\s*(?:@圖片\d+\s*(?:是|[=＝:：])|S[1-8]\s*(?:聲線\s*)?[=＝:：]|S[1-8]\s*(?:台詞|無台詞|閉嘴))/i.test(line)).join('\n').trim();
    if (other) $('shared').value = current + '\n' + other;
  }
}

function commonSettingsUpdate(body) {
  const occupied = new Set(imageReferences().map(ref => ref.slot));
  const changes = [];
  for (const row of body.split(/\r?\n/).map(line => line.trim()).filter(Boolean)) {
    const binding = row.match(/^@圖片\s*([1-8])\s*[=＝]\s*([^\r\n=＝]+?)(?:\s*[=＝]\s*(S[1-8])(?:\s*聲線)?)?$/i);
    const voice = row.match(/^(S[1-8])(?:\s*聲線)?\s*[=＝:：]\s*(.+)$/i);
    const scene = row.match(/^(?:共同|固定)?場景\s*[:：=＝]\s*(.+)$/);
    if (binding) {
      const [, slot, name, role] = binding;
      if (!occupied.has(Number(slot))) throw new Error('請先放入 @圖片' + slot + '。');
      changes.push([new RegExp('^@圖片\\s*' + slot + '\\s*(?:是|[=＝:：])'), '@圖片' + slot + '＝' + name.trim() + '＝' + (role?.toUpperCase() ?? 'S' + slot)]);
    } else if (voice) {
      const role = voice[1].toUpperCase();
      changes.push([new RegExp('^' + role + '(?:\\s*聲線)?\\s*[=＝:：]', 'i'), role + '＝' + voice[2]]);
    } else if (scene) {
      changes.push([/^(?:共同|固定)?場景\s*[:：=＝]/, '共同場景：' + scene[1]]);
    } else {
      throw new Error('共同設定有一行無法辨識：' + row);
    }
  }
  if (!changes.length) throw new Error('請填入要更新的共同設定。');
  const lines = $('shared').value.trim().split(/\r?\n/).filter(Boolean);
  for (const [key, value] of changes) {
    const index = lines.findIndex(line => key.test(line.trim()));
    if (index < 0) lines.push(value);
    else lines[index] = value;
  }
  return lines.join('\n');
}

function shootingSnapshot() {
  const req = job?.request;
  const resolution = req ? requestResolution(req) : Number($('resolution').value);
  return {
    resolution,
    aspect: req?.aspect ?? $('aspect').value,
    sampling_steps: Number(req?.sampling_steps ?? $('steps').value),
    sound_mode: req?.sound_mode ?? $('sound').value,
    mode: req?.mode ?? $('mode').value,
    seconds: dishSeconds(),
    locked: Boolean(job),
    ...(selectedSegmentSeconds() ? {segment_seconds: selectedSegmentSeconds(), fixed_segment_seconds: selectedSegmentSeconds()} : {}),
  };
}
function commitShooting(spec) {
  for (const [field, value] of Object.entries({resolution: spec.resolution, aspect: spec.aspect,
      steps: spec.sampling_steps, sound: spec.sound_mode, mode: spec.mode}))
    $(field).value = String(value);
  syncPills();
}
function scopedStoryboardEdit(message) {
  if (/^\s*(?:先聊|只聊|只想聊|只討論|先別改|先不改|先不要改|不要改|不改|不要寫稿)/.test(message)) return null;
  if (!/(?:只改|只修改|請改|修改|調整|重寫|換掉|改成|改為|改用)/.test(message)) return null;
  const acts = [...new Set([...message.matchAll(/\bACT[ \t]*([0-9]{1,2})(?![0-9])/gi)].map(m => Number(m[1])))];
  const shots = [...new Set([...message.matchAll(/第[ \t]*([0-9]{1,2})[ \t]*鏡/g)].map(m => Number(m[1])))];
  if (!acts.length && !shots.length && !/(?:只改|只修改).{0,12}(?:這一鏡|這鏡|這段|一鏡)/.test(message)) return null;
  if (acts.length !== 1 || shots.length > 1) return {ambiguous: true};
  return {act: acts[0] - 1, shot: shots.length ? shots[0] - 1 : null};
}
function commandProse(message) {
  // Dialogue punctuation and literal commands spoken by a character are not user intent.
  return message.replace(/「[^」]*」|『[^』]*』|“[^”]*”|＂[^＂]*＂|"[^"]*"/g, ' ');
}
function discussingCue(message) {
  const cue = commandProse(message).trim();
  if (/(?:^(?:蕉彌[，、:\s]*)?(?:先聊|只聊|只想聊|只討論|先別(?:改|寫)|先不(?:改|寫)|先不要(?:改|寫)|不要改|不改|不要寫稿)|(?:不用|先不用|暫時不必|不要|別急著)\s*(?:寫|出|交)(?:任何)?(?:稿|分鏡))/.test(cue)) return true;
  if (wantsPreview(cue)) return false;
  if (/^(?:請|幫我|請幫我|麻煩(?:幫我)?)\s*(?:寫|整理|規劃|出|給我|做|調整|改)/.test(cue)) return false;
  return /(?:[?？]$|(?:你覺得|你怎麼看|(?:想|要)知道|想問|我在想|有什麼(?:想法|建議)|是要.{0,16}還是|會不會|行不行|可以嗎|起來嗎|好不好|適合嗎|能接嗎|會怎樣)[^。！!]{0,24}[。]?$)/.test(cue);
}
function wantsShortOutline(message) {
  const cue = commandProse(message);
  if (/^(?:寫|整理|產生)(?:全片)?大綱[。！!]?$/u.test(cue.trim())) return true;
  if (/(?:不要|先別|不用|先不用|先不必)\s*(?:看|寫|給|出|列|整理)(?:任何|完整|全片|故事)?(?:大綱|故事方向)/.test(cue) ||
      /(?:先聊|只聊|只討論|先講講)/.test(cue)) return false;
  return /(?:先|只|想|給我|讓我|我要|幫我|請).{0,12}(?:看|寫|給|出|列|整理|做|說).{0,9}(?:大綱|故事方向)|(?:大綱|故事方向).{0,10}(?:先看|給我看|我看看)/.test(cue);
}
function editsShortOutline(message, turns) {
  const cue = commandProse(message);
  if (wantsPlainChat(message) || wantsPreview(message) || shootingIntent(message) ||
      /[？?]|怎麼|覺得|^(?:開拍|開炒|生成)|(?:直接|開始)(?:拍|生成)|分鏡|提示詞/.test(cue)) return false;
  const previous = turns.findLast(t => t.role === 'assistant');
  return Boolean(previous && !previous.studioDraft && /^開場：/m.test(previous.content) &&
    /^收尾：/m.test(previous.content) && /(?:改一下|改成|換成|拿掉|保留|留著|不要有|結尾.{0,12}(?:改|換|留))/.test(cue));
}
function wantsPlainChat(message) {
  return /(?:先聊|只聊|只想聊|只討論|先講講|聊一下|聊聊|先說說|聊就好|講講.{0,14}就好)/.test(commandProse(message));
}
function casualStoryIdea(message) {
  return /(?:我在想|我想到|我有個|我想做個|我想做一個|我想做一支|我想做一部|有個點子|有個怪點子|如果有|如果一間|如果一個|搞個|來個)/.test(commandProse(message));
}
function continuationCue(message) {
  const cue = commandProse(message).trim().replace(/^(?:蕉彌|蕉猿)\s*[，、：:,]?\s*/, '');
  return /^(?:(?:幫我|請|我要|我們|那就|那我們)\s*)?(?:續拍|接拍|接著拍|接下來(?:這段)?[要來想]?拍|(?:延續|接續|接著|接)(?:剛才|剛剛|上一段|上段|前一段)|(?:從|沿用)(?:上一段|上段|剛才|剛剛)(?:的)?(?:接|尾幀|結尾|動作)|照(?:上一段|剛才|剛剛)的(?:尾巴|結尾|末幀)接|第[二三四五六七八九十2-9]段|下一段(?:[，、：:,\s]|(?:要|來|想)?拍|換|接著|改成))/.test(cue) ||
    (wantsPreview(cue) && /(?:續拍|接拍|延續|接續)(?:上|前|剛)/.test(cue));
}
function wantsPreview(message) {
  const cue = commandProse(message);
  if (/(?:先聊|只聊|只討論)/.test(cue)) return false;
  return /(?:先(?:幫我|請)?(?:給我|出|寫|看|整理|給|列)(?:一下|個|一個|一版|大概|份)?\s*(?:拍攝)?(?:提示詞|分鏡|稿)|(?:提示詞|分鏡|稿).{0,16}(?:我先看|給我看|我看看|先看看)|(?:分鏡|提示詞|稿).{0,10}(?:我過目|讓我先看)|(?:只(?:要|出|寫)|做(?:個|一個|一版))\s*(?:提示詞|分鏡|稿)(?=\s*(?:讓我|給我|我看|[，。！？?]|$))|(?:給我|讓我)看(?:一下|一眼|看)?\s*(?:拍攝)?(?:提示詞|分鏡|稿))/.test(cue);
}
function shootingIntent(message) {
  const cue = commandProse(message).trim().replace(/^(?:蕉彌|蕉猿)\s*[，、：:,]?\s*/, '');
  if (wantsPreview(cue) || /[?？]|(?:你覺得|怎麼拍比較|要不要|能不能|可不可以|好不好|怎麼樣)[。！!？?]?$/.test(cue) ||
      /(?:先聊|只聊|只討論|先看稿|先看分鏡|只寫稿|暫不拍|(?:不要|先別|先不|不用|暫不|別急著)\s*(?:開炒|開拍|生成|渲染|拍攝|續拍|接拍|拍[。！!，、,]|拍$))/.test(cue)) return '';
  if (continuationCue(cue)) return 'continue';
  if (/^(?:重拍|重炒|改(?:成|為)拍)/.test(cue)) return 'retake';
  if (/^(?:(?:幫我|請|我要|我想|來|試著|直接)\s*)?(?:粗\s*cue\b|拍(?:一段|一支|一部|支|個|攝|成)|拍(?=\s|[：:]))/i.test(cue) || /^(?:幫我|我要)\s*拍/.test(cue)) return 'shoot';
  return '';
}
function continuationBase() {
  const dish = latestDish();
  const take = dish?.selected ?? (dish?.attempts?.length ?? 0) - 1;
  const attempt = dish?.attempts?.[take];
  if (!job || job.status !== 'kitchen_ready' || job.kitchen?.serving || !attempt?.clips?.length ||
      !attempt.clips.every(index => previewable(job.segments[index]))) return null;
  return {jobId: job.id, dish: job.kitchen.dishes.length - 1, take, clips: [...attempt.clips]};
}
async function adoptForContinuity(base, order) {
  const matches = current => current && JSON.stringify(current) === JSON.stringify(base);
  if (!matches(continuationBase())) {
    showFeedback('上一段版本已改變或還沒拍好。這份續拍稿保留，請用目前毛片重新下 CUE。');
    return false;
  }
  if (latestDish().selected === undefined) {
    if (!await act('film/kitchen/adopt', {attempt: base.take})) return false;
    if (!matches(continuationBase()) || latestDish().selected !== base.take || pendingOrder !== order) {
      showFeedback('沒能確認上一段採用的版本，沒有送出續拍。');
      return false;
    }
  }
  return true;
}
function trialTiming(cue, selected = 'auto', resolution = 480, segment = null) {
  const prose = commandProse(cue);
  const min = prose.match(/(?:大概拍|總長|全片|大概|約|拍|片長)\s*(\d+(?:\.\d+)?|[一二兩三四五])\s*分鐘/);
  const total = prose.match(/(?:總共|全片|總長|片長|大概拍|拍|做成)\s*(\d+)\s*秒/);
  const cap = prose.match(/(?:每段(?:最多)?\s*(5|6|10|15)\s*秒|(5|6|10|15)\s*秒(?:一段|\/段))/);
  const small = {一:1,二:2,兩:2,三:3,四:4,五:5};
  return {total: min ? Math.round((small[min[1]] ?? Number(min[1])) * 60) : total ? Number(total[1]) :
    selected === 'auto' ? 30 : Number(selected), cap: cap ? Number(cap[1] || cap[2]) : segment ?? recommendedCap(resolution)};
}
async function startTrial(cue, total, cap) {
  if (!cue) return showFeedback('請在聊天輸入「試寫：」加上想拍的劇情。');
  if (job || pending || restoring || storyboard?.state === 'writing')
    return showFeedback('請在空桌或未開拍的分鏡開試寫。');
  const spec = shootingSnapshot();
  if (cap > recommendedCap(spec.resolution)) return showFeedback(spec.resolution + 'P 每段最多 ' + recommendedCap(spec.resolution) + ' 秒。');
  if (!Number.isInteger(total) || total < 5 || total > 300)
    return showFeedback('試寫全片請選 5–300 秒。');
  applyChatBindings(cue);
  if (!$('shared').value.trim() && !localSlots.some(Boolean))
    $('shared').value = '場景、人物與服裝依本桌分鏡一路延續；只拍使用者指定的角色。';
  if (/(?:要有對白|加入對白|要有台詞|[「『“])/.test(cue) && spec.sound_mode === 'auto') spec.sound_mode = 'dialogue';
  return startStoryboard(total, cap, cue, spec, 'simulate');
}
async function directorOrder(message) {
  const trial = message.match(/^(?:試寫不開拍|試寫|模擬製片)\s*[：:，,]?\s*([\s\S]*)$/u);
  if (trial) {
    const cue = trial[1].trim() || directorTurns.findLast(t => t.role === 'user')?.content || '';
    const t = trialTiming(cue, dishSeconds(), Number($('resolution').value), selectedSegmentSeconds());
    return startTrial(cue, t.total, t.cap);
  }
  const setupCommand = message.match(/^(?:更新)?共同設定[ \t]*[：:]?[ \t]*(?:\r?\n([\s\S]*))?$/);
  if (setupCommand) {
    try {
      if (!setupCommand[1]?.trim()) return showFeedback('請在「共同設定」下一行填入內容。');
      const updated = commonSettingsUpdate(setupCommand[1]);
      const changed = $('shared').value.trim() !== updated;
      if (changed && job) {
        if (!canOrder()) return showFeedback('請先停爐，再更新共同設定。');
        pending = true;
        try {
          await post('film/kitchen/shared', {id: job.id, shared: updated}, '儲存共同設定');
          sharedDirty = false;
          await sync(job.id);
        } finally {
          pending = false;
          render();
        }
      } else {
        $('shared').value = updated;
      }
      directorTurns.push({role: 'user', content: message}, {
        role: 'assistant', content: changed ? '共同設定已寫入，可以打開確認。' : '共同設定已經是這個版本。'
      });
      if (changed && storyboardSettingsChanged() && ['ready', 'outlined'].includes(storyboard.state)) {
        storyboardAuto = null;
        await storyboardAction('stale');
      }
      $('menu').value = '';
      autoGrow();
      showFeedback('');
      saveTable();
      renderProjectOptions();
      render();
    } catch (error) { showFeedback(error.message); }
    return;
  }
  const outlineOnly = wantsShortOutline(message) || (!job && !storyboard && editsShortOutline(message, directorTurns));
  const discussOnly = !outlineOnly && (wantsPlainChat(message) || discussingCue(message));
  const outlinePeek = outlineOnly && message.length <= 3500;
  const quickChat = !outlineOnly && message.length <= 3500 &&
    !/(?:素材庫|曲庫|圖庫|找圖|LoRA|提示圖|@(?:圖片|图片|image)|^共同設定)/i.test(message) &&
    !localSlots.some(Boolean) && !job &&
    (discussOnly || (!storyboard && !pendingOrder && !wantsPreview(message) && !shootingIntent(message) && casualStoryIdea(message)));
  const textOnly = outlinePeek || quickChat;
  const scopedTarget = !discussOnly && !outlineOnly ? scopedStoryboardEdit(message) : null;
  if (scopedTarget?.ambiguous && (!storyboardFocus || /\bACT[ \t]*[0-9]|第[ \t]*[0-9]+[ \t]*鏡/i.test(message)))
    return showFeedback('請一次指定一段或一鏡，原稿不動。');
  const previewOnly = !discussOnly && wantsPreview(message);
  const intent = !discussOnly && !outlineOnly ? shootingIntent(message) : '';
  const actionText = message.trim().replace(/^(?:蕉彌[，、：:,\s]+)?(?:來吧|好啊|好|可以|那就)[，、：:。!！\s]*/u, '');
  const target = !discussOnly && !outlineOnly && !intent ? (scopedTarget && !scopedTarget.ambiguous ? scopedTarget : storyboardFocus) : null;
  const shootCommand = /^(?:(?:(?:用)?這版\s*)?(?:(?:直接)?(?:開炒|開拍|生成)|開始生成)(?:[\s，、：:,。！!]+(?:開拍|開炒|直接生成))*|這版可以拍|(?:就)?照這版拍)(?:吧|了|啦)?[。！!]?$/u;
  if (target && !shootCommand.test(actionText)) {
    if (storyboard?.state !== 'ready' || job || storyboardSettingsChanged())
      return showFeedback('請先打開一版未開拍且設定未變動的完整分鏡，原稿不動。');
    const act = storyboard.current.acts[target.act];
    if (!act || (target.shot !== null && !act.shots?.[target.shot]))
      return showFeedback('找不到你指定的段落或鏡頭，原稿不動。');
    if (await storyboardAction('revise', {...target, version: storyboard.current.version, instruction: message})) {
      directorTurns.push({role: 'user', content: message});
      storyboardAt = directorTurns.length;
      storyboardFocus = storyboardShowVersion = null;
      $('menu').value = '';
      autoGrow();
      saveTable();
      render();
    }
    return;
  }
  const direct = shootCommand.test(actionText) ? null : actionText.match(/^(?:直接生成|直接開炒|直接開拍)[：:\s]+([\s\S]+)$/)
    ?? message.match(/^([\s\S]+?)[\r\n]+(?:直接生成|直接開炒|直接開拍)[。！!]?$/);
  const holdRender = outlineOnly || textOnly || previewOnly || /(?:不要|先不|暫不|別|不必)\s*(?:開炒|開拍|直接生成|開始生成|渲染)/.test(commandProse(message));
  if (!discussOnly && !holdRender && (direct || shootCommand.test(actionText))) {
    if (direct && !job && canOrder()) return handoffDraft(direct[1].trim(), dishSeconds(), true);
    if (storyboard) {
      if (!job) {
        if (storyboard.current?.prompt_test) return showFeedback('這桌是試寫，不會送 H3。正式拍攝請新開一桌。');
        if (storyboard.state === 'outlined') return prepareStoryboard(true);
        return cookStoryboard();
      }
      if (!direct && pendingOrder?.jobId === job.id) {
        $('menu').value = '';
        autoGrow();
        return cookPending();
      }
      if (!direct) return showFeedback('上一段已拍完。請說「延續上一段，接下來……」，或指示要重拍什麼。');
    }
    if (!canOrder()) return showFeedback('這桌目前無法開炒，可以先聊劇情。');
    if (!job || !direct || shootingIntent(direct[1].trim()) !== 'continue') {
      if (direct) await placeOrder(direct[1].trim());
      if (!pendingOrder || (!direct && job && pendingOrder.jobId !== job.id))
        return showFeedback('先跟蕉彌聊一版，或貼上要生成的提示詞。');
      $('menu').value = '';
      autoGrow();
      return cookPending();
    }
  }

  if (storyboard?.state === 'writing' && !job) return showFeedback('這版分鏡正在寫，等蕉彌寫完再下新的 CUE。');
  if (storyboard?.current?.prompt_test && !job && !discussOnly && !outlineOnly)
    return showFeedback('這桌是試寫。用「試寫：新 CUE」可以再跑；正式拍攝請新開一桌。');
  const continuation = !discussOnly && !outlineOnly && !textOnly &&
    ((direct ? shootingIntent(direct[1].trim()) : intent) === 'continue' || (previewOnly && continuationCue(message)));
  const base = continuation ? continuationBase() : null;
  if (continuation && !base) return showFeedback('找不到這桌已完成的上一段毛片，沒有開始續拍。');
  if (intent === 'retake' && job && (nextAction() !== 'repeat' || !canOrder()))
    return showFeedback('這版已採用或正在拍。要往後接就說「延續上一段」，原片不動。');
  if (!job && !discussOnly && !outlineOnly && !textOnly) applyChatBindings(message);
  const past = base && latestDish().attempts[base.take];
  const lastShot = base ? job.segments[base.clips.at(-1)] : null;
  const sceneTail = lastShot?.director_plan?.ending ?? lastShot?.director_plan?.event ?? lastShot?.brief ?? '';
  const oldDraft = past ? [past.menu.slice(-6500), sceneTail && ('前一段最後的畫面：' + sceneTail.slice(-1200))].filter(Boolean).join('\n\n') : pendingOrder?.menu ?? (storyboard
    ? directorTurns.findLast(turn => turn.studioDraft)?.studioDraft ?? '' : '');
  const seconds = directorOrderSeconds(message);
  const settingsAtSend = shootingSnapshot();
  let checkedShooting = null;
  let assetsAtSend = '';
  const userTurn = {role: 'user', content: message};
  const history = [...directorTurns, userTurn];
  jumpLatest();
  directorTurns = history;
  directorRequestFailed = false;
  directorStatus = {phase: 'connecting'};
  directorThinking = pending = true;
  renderDirectorMeter();
  $('menu').value = '';
  autoGrow();
  showFeedback('');
  render();
  let draft;
  try {
    if (!job && !textOnly) await uploadSlots(showFeedback);
    userTurn.studioImages = imageReferences().map(({slot, src}) => {
      const asset = !job && localSlots[slot - 1]?.id;
      return {slot, src: asset ? 'api/film/kitchen/asset?id=' + encodeURIComponent(asset) : src};
    });
    saveTable();
    showFeedback('');
    const activeSlots = () => job ? (job.request?.image_slots ?? []) : localSlots.map(item => item?.id || item?.src || null);
    assetsAtSend = JSON.stringify(activeSlots());
    const result = await api('api/film/kitchen/chat', {
      method: 'POST',
      headers: {'Content-Type': 'application/json', 'X-Banana-Control': 'teppan-chat'},
      body: JSON.stringify({
        history: history.slice(compactedTurns).map(({role, content}, index, turns) => ({role, content:
          base && index === turns.length - 1 ? content + '\n這是同一部影片的新一段，不是重寫上一段。沿用上一段已出片的角色、服裝、場景與可銜接動作，除非本輪明確更改；時間從本段 00:00 起算。只交下一段完整分鏡。' : content})), summary: directorSummary,
        draft: oldDraft, shared: $('shared').value, preset: activePreset,
        aspect: job?.request?.aspect ?? $('aspect').value,
        seconds: settingsAtSend.seconds,
        shooting: settingsAtSend,
        turn_mode: outlinePeek ? 'outline' : quickChat ? 'quick_chat' : (outlineOnly || discussOnly) ? 'discussion' : previewOnly ? 'preview' : 'auto',
        image_slots: job ? (job.request?.image_slots ?? []) : localSlots.map(item => item?.id || null),
        slots_summary: imageReferences().map(ref => {
          const item = !job ? localSlots[ref.slot - 1] : null;
          return '@圖片' + ref.slot + (item?.name ? '＝' + item.name : '');
        }).join('、')
      })
    }, '蕉彌想劇本');
    const reply = result.reply.trim();
    if (!reply) throw new Error('蕉彌沒有回傳內容，請重試。');
    const keep = reply === '@KEEP_PROMPT';
    const block = reply.match(/^```draft\s*\r?\n([\s\S]*?)^\s*```\s*$/im);
    const parsedDraft = keep ? message : (block?.[1]?.trim() || '');
    checkedShooting = result.draft_status === 'draft' ? result.shooting : null;
    const serverWithheld = outlineOnly || textOnly || discussOnly || ['chat', 'clarify'].includes(result.draft_status);
    const claimedDelivery = !serverWithheld && !parsedDraft && (
      /(?:直接出完整稿|(?:完整|最終)分鏡稿[^`\n]{0,40}|已產生的稿|這版分鏡|改好了|改成\s*\d+\s*秒了)[：:！!。]?/m.test(reply)
      || /^【(?:規格|共同設定|\d+:\d+)/m.test(reply)
      || /\*\*(?:完整|最終)[^*]*$/.test(reply)
    );
    if (claimedDelivery) {
      throw new Error('蕉彌只回報要交稿但未附上完整分鏡區塊，上一版已保留；請重試。');
    }
    directorSummary = result.summary ?? directorSummary;
    compactedTurns += result.removed_turns ?? 0;
    if (checkedShooting && (JSON.stringify(settingsAtSend) !== JSON.stringify(shootingSnapshot()) || assetsAtSend !== JSON.stringify(activeSlots()))) {
      throw new Error('你在回覆期間變更了拍攝設定。上一版保留，請依新設定再送一次。');
    }
    draft = serverWithheld ? undefined : parsedDraft || undefined;
    directorTurns = [...history, {role: 'assistant', studioDraft: draft, content: keep
      ? '收到完整拍攝稿。可以直接開炒，或告訴我想調整哪裡。'
      : block ? reply.replace(block[0], '').trim() || '這版分鏡好了。' : reply}];
    if (draft && !checkedShooting && !storyboard && seconds !== null) {
      if (pendingOrder) pendingOrder.seconds = seconds;
      savePending();
      syncPills();
    }
  } catch (error) {
    directorRequestFailed = true;
    directorTurns = history.slice(0, -1);
    $('menu').value = message;
    autoGrow();
    showFeedback(storyboard ? '新版沒寫成，保留原稿。' + error.message : error.message);
  } finally {
    directorThinking = pending = false;
    directorStatus = {phase: directorRequestFailed ? 'error' : 'ready'};
    renderDirectorMeter();
    render();
  }
  if (draft) {
    const deliveredTurns = directorTurns;
    if (!job) {
      if (checkedShooting) {
        const sharedBefore = $('shared').value;
        applyDraftSetup(draft);
        const accepted = await startStoryboard(checkedShooting.total_seconds, checkedShooting.segment_seconds,
          draft, checkedShooting, previewOnly ? 'preview' : intent === 'shoot' && !holdRender);
        if (!accepted) $('shared').value = sharedBefore;
      } else {
        applyDraftSetup(draft);
        await handoffDraft(draft, seconds ?? dishSeconds(), previewOnly ? 'preview' : intent === 'shoot' && !holdRender && Boolean(storyboardTiming(draft)));
      }
    } else if (canOrder()) {
      const menu = draft;
      await placeOrder(menu, checkedShooting?.total_seconds ?? seconds ?? dishSeconds(), history.length);
      if (pendingOrder?.menu === menu && pendingOrder?.studioTurn === history.length && deliveredTurns === directorTurns) {
        if (base) pendingOrder.continuation = base;
        if (intent === 'retake') pendingOrder.retake = true;
        savePending();
        saveTable();
        if ((base || pendingOrder.retake) && !holdRender && checkedShooting) await cookPending();
      }
    } else {
      showFeedback('目前這桌無法開拍，稿件已留在對話。');
    }
  }
  saveTable();
  renderProjectOptions();
  render();
}

function looksLikeActScript(value) {
  const hasActHeading = /^[ \t]*(?:#{1,6}[ \t]+)?(?:【[ \t]*)?ACT[ \t]*\d+[ \t]*(?:[｜|:：】][^\r\n]*)?[ \t]*\r?$/im.test(value);
  const hasAct = /^[ \t]*(?:#{1,6}[ \t]+)?(?:【[ \t]*)?ACT[ \t]*\d+/im.test(value);
  const namedShot = /^[ \t]*(?:#{1,6}[ \t]+)?(?:【[ \t]*)?(?:SHOT|鏡頭|镜头)[ \t]*\d+/im.test(value);
  const timedShot = /^[ \t]*(?:【[ \t]*)?\d+(?::\d+){0,2}(?:\.\d+)?[ \t]*(?:s|秒)?[ \t]*[-–—－~～至][ \t]*(?:\d+(?::\d+){0,2}(?:\.\d+)?|[?？])[ \t]*(?:s|秒)?[ \t]*】?[ \t]*\r?$/im.test(value);
  return hasActHeading || (hasAct && (namedShot || timedShot)) ||
    /^[ \t]*(?:#{1,6}[ \t]+)?(?:【[ \t]*)?(?:片段|分段|第)[ \t]*\d+[ \t]*段?[ \t]*[（(｜|:：][ \t]*\d+(?::\d+){0,2}(?:\.\d+)?[ \t]*(?:s|秒)?[ \t]*[-–—－~～至]/im.test(value);
}
function looksLikeStandaloneTimedShots(value) {
  return /^[ \t]*(?:#{1,6}[ \t]+)?(?:【[ \t]*)?(?:SHOT|鏡頭|镜头)[ \t]*\d+[ \t]*(?:[｜|:：][ \t]*)?[（(]?[ \t]*\d+(?::\d+){0,2}(?:\.\d+)?[ \t]*(?:s|秒)?[ \t]*[-–—－~～至][ \t]*(?:\d+(?::\d+){0,2}(?:\.\d+)?|[?？])[ \t]*(?:s|秒)?[ \t]*[）)]?[ \t]*】?[ \t]*\r?$/im.test(value);
}
function manualContinuationCue(value) {
  return /^(?:(?:蕉彌|蕉猿)[\s，、：:,]*)?(?:(?:幫我|請|我要|我們|那就|那我們)\s*)?(?:續拍|接拍|接著拍|(?:延續|接續|接著|接)\s*(?:剛才|剛剛|上一段|上段|前一段)|(?:從|沿用)\s*(?:上一段|上段|剛才|剛剛)(?:的)?(?:接|尾幀|結尾|動作))/.test(value);
}
async function importActScript(raw) {
  if (job || pending || restoring || storyboard?.state === 'writing')
    return showFeedback('請在未開拍的桌子匯入 ACT 原稿。');
  if (!directorEnabled) return showFeedback('蕉彌 27B 還沒連線，原稿已保留。');
  pending = true;
  showFeedback('');
  render();
  try {
    applyChatBindings(raw);
    const settings = await firstRequest('', dishSeconds());
    if (!saveTable()) return;
    const result = await storyboardPost('storyboard', {action: 'import_script', table: tableId, story: raw, settings,
      preview: true, composer_seconds: $('seconds').value}, '匯入逐鏡 ACT');
    storyboard = result;
    $('shared').value = result.current.settings.kitchen_shared_setup;
    storyboardFocus = storyboardAuto = storyboardShowVersion = null;
    storyboardAt = directorTurns.length + 2;
    pendingOrder = null;
    savePending();
    directorTurns.push({role: 'user', content: raw}, {role: 'assistant',
      content: '已匯入 ' + result.current.acts.length + ' 段 ACT，保留原稿。' +
        (result.test_error ? '備稿沒有啟動，原稿仍可查看。' : '27B 正在備稿，不送 H3。')});
    $('menu').value = '';
    autoGrow();
    saveTable();
    renderProjectOptions();
    showStoryboard(true);
  } catch (error) {
    showFeedback(error.message);
  } finally {
    pending = false;
    render();
  }
}
function looksLikeNative(value) {
  const src = value.trim().replace(/^\x60{3}(?:text|h3|plaintext)?\s*\n/i, '');
  if (!/^(?:subject_definitions\s*:|===\s*CLIP\s+\d+)/i.test(src)) return false;
  return ['subject_definitions','summary','retention_analysis','detailed_description','overall_soundscape','non_diegetic_music']
    .every(key => new RegExp('^\\s*' + key + '\\s*:', 'mi').test(src));
}
function renderNativeMode() {
  $('native-mode').textContent = nativeMode ? '手動全咒' : '蕉彌導演';
  $('native-mode').setAttribute('aria-pressed', String(nativeMode));
  $('native-mode').disabled = Boolean(job || pending || restoring || storyboard?.state === 'writing' ||
    storyboardAuto || storyboard?.current?.prompt_test);
  $('native-tip').textContent = nativeMode
    ? '可直接寫粗 CUE，開拍時 27B 轉成六欄。已有六欄可直送；送出箭頭只檢查。'
    : looksLikeNative($('menu').value) ? '看起來是 H3 全咒，要切到手動全咒嗎？' : '';
  $('native-tip').hidden = !$('native-tip').textContent;
  const roughTable = Boolean(job?.request?.teppan_rough_cue);
  $('native-start').textContent = roughTable && nextAction() === 'repeat' ? '重拍整道' : '開拍';
  $('native-start').hidden = !nativeMode || Boolean(job && !roughTable);
  $('native-start').disabled = $('native-start').hidden || !canOrder() || !$('menu').value.trim();
}
$('native-mode').onclick = () => {
  if ($('native-mode').disabled) return;
  nativeMode = !nativeMode;
  scheduleEstimate();
  showFeedback('');
  saveTable();
  render();
};
$('native-start').onclick = () => submitNative('start');
async function submitNative(action) {
  if (!nativeMode || (job && !job.request?.teppan_rough_cue) || !canOrder() || storyboard?.state === 'writing' || storyboard?.current?.prompt_test) return;
  const raw = $('menu').value.trim();
  if (isAiGuide(raw)) return showFeedback('這是給 AI 的教學。請把 AI 回傳的【逐鏡稿】貼到這裡。');
  if (!raw) return;
  const rough = !looksLikeNative(raw);
  if (rough && (looksLikeActScript(raw) || looksLikeStandaloneTimedShots(raw))) {
    if (job) return showFeedback('請另開一桌匯入 ACT 原稿。');
    return importActScript(raw);
  }
  if (job && !rough) return showFeedback('這桌請使用粗 CUE 續拍。');
  if (rough && manualContinuationCue(raw) && (!job || latestDish()?.selected === undefined)) {
    return showFeedback('請先採用上一段毛片，再送出續拍。');
  }
  if (job && action === 'validate') {
    scheduleEstimate();
    return;
  }
  pending = true;
  showFeedback('');
  render();
  try {
    let body;
    if (job) {
      body = {action: nextAction(), id: job.id, menu: raw, seconds: dishSeconds()};
    } else {
      const settings = await firstRequest(rough ? raw : '', dishSeconds());
      settings.kitchen_menu = raw;
      settings.prompt = raw;
      body = {action, rough, settings};
    }
    const result = await storyboardPost('native', body, action === 'validate' ? '檢查提示詞' : '手動開拍');
    if (action === 'validate') {
      saveTable();
      showFeedback('格式通過：' + result.segments + ' 段，約 ' + Number(result.duration).toFixed(2) + ' 秒。未送 H3。');
      return;
    }
    job = result;
    pendingOrder = null;
    savePending();
    $('menu').value = '';
    scheduleEstimate();
    autoGrow();
    localStorage.setItem(storageKey, result.id);
    saveTable();
    await sync(result.id);
    jumpLatest();
  } catch (error) {
    showFeedback(error.message);
  } finally {
    pending = false;
    render();
  }
}
$('menu-form').onsubmit = event => {
  event.preventDefault();
  const menu = $('menu').value.trim();
  if (!menu || !(canOrder() || canChat())) return;
  if (isAiGuide(menu)) return showFeedback('這是給 AI 的教學。請把 AI 回傳的【逐鏡稿】貼到這裡。');
  if (nativeMode) return submitNative('validate');
  if (looksLikeActScript(menu) && !looksLikeNative(menu)) return importActScript(menu);
  if (looksLikeNative(menu)) return showFeedback('看起來是 H3 全咒。請切到「手動全咒」再檢查或開拍。');
  if (job && canOrder() && CAST_COMMAND.test(menu)) return castOrder(menu);
  if (!directorKnown) return showFeedback('蕉彌還在連線，這句先留在輸入框。');
  if (directorEnabled) return directorOrder(menu);
  if (!job || job.request?.teppan_h3_27b) return showFeedback('蕉彌 27B 尚未連線，內容已保留。也可以切換手動全咒。');
  placeOrder(menu);
};
document.querySelectorAll('#quick-prompts [data-quick]').forEach(btn => {
  btn.onclick = () => {
    const text = btn.dataset.quick || '';
    if (!text) return;
    if (text === '整理大綱') {
      closeSheets();
      $('menu').value = text;
      $('menu-form').requestSubmit();
      return;
    }
    closeSheets();
    const cur = $('menu').value.trim();
    $('menu').value = cur ? cur + '\n' + text : text;
    autoGrow();
    $('menu').focus();
  };
});
if ($('build-tag')) {
  fetch('api/health', {cache: 'no-store'}).then(r => r.json()).then(h => {
    const c = h?.version?.commit;
    $('build-tag').textContent = c && c !== 'unknown' ? c.slice(0, 7) : 'fix-1202';
  }).catch(() => { $('build-tag').textContent = 'fix-1202'; });
}
$('menu').addEventListener('keydown', event => {
  // 電腦上 Enter 送出、Shift+Enter 換行；手機輸入法照常換行。
  if (event.key === 'Enter' && !event.shiftKey && !event.isComposing && matchMedia('(pointer: fine)').matches &&
      $('menu-image-suggestions').hidden) {
    event.preventDefault();
    $('menu-form').requestSubmit();
  }
});
$('stop').onclick = () => perform('stop');
async function castOrder(command) {
  const needsImage = !/^\s*(?:移除|刪除)/.test(command);
  if (needsImage && !castImage) return showFeedback('換角要先按 ＋ 放一張新角色的圖。');
  if (pending) return;
  pending = true;
  render();
  try {
    let image = null;
    if (needsImage) {
      if (!castImage.id) {
        const bytes = await castImage.file.arrayBuffer();
        const asset = await api('api/upload', {method: 'POST',
          headers: {'X-Filename': encodeURIComponent(castImage.file.name)}, body: bytes}, '上傳換角新圖');
        castImage.id = asset.id;
      }
      image = castImage.id;
    }
    await post('film/kitchen/cast', {id: job.id, command, image}, '換角');
    releaseSlot(castImage);
    castImage = null;
    $('menu').value = '';
    autoGrow();
    sharedDirty = false;
    showFeedback('');
    await sync(job.id);
    $('chat').scrollTop = $('chat').scrollHeight;
  } catch (error) {
    showFeedback(error.message);
  } finally {
    pending = false;
    render();
  }
}
$('shared').addEventListener('input', () => { if (job) sharedDirty = true; });
$('save-shared').onclick = async () => {
  if (!job || pending) return;
  pending = true;
  try {
    await post('film/kitchen/shared', {id: job.id, shared: $('shared').value}, '儲存共同設定');
    sharedDirty = false;
    presetFeedback('共同設定已儲存，下一段開始照新的設定拍。');
    await sync(job.id);
  } catch (error) {
    presetFeedback(error.message);
  } finally {
    pending = false;
    render();
  }
};
$('upscale').onchange = render;
async function switchHistory(key) {
  if (!key || historyBlocked()) return;
  const local = key.startsWith('table:');
  const targetTable = local ? storedTables[key.slice(6)] : null;
  if (local && !targetTable) return;
  const targetJob = local ? targetTable.jobId : key;
  if (targetTable?.id === tableId || (!local && targetJob === job?.id)) return;
  restoring = true;
  updateHistoryControls();
  try {
    const result = targetJob ? await api('api/mv/status?id=' + encodeURIComponent(targetJob)) : null;
    if (targetJob && !result?.kitchen) throw Error('找不到這桌的作品，先保留目前這桌。');
    if (saveTable() === false) throw Error('目前這桌尚未保存，先不切換。');
    resetTableView();
    if (local) await openTable(targetTable.id, result);
    else setCurrentJob(targetJob, result);
    closeSheets();
    renderProjectOptions();
    jumpLatest();
  } catch (error) {
    historyLoadError = error.message;
  } finally {
    restoring = false;
    render();
  }
}

function resetTableView() {
  viewEpoch++;
  tableId = null;
  nativeMode = false;
  storyboard = storyboardFocus = storyboardAuto = storyboardShowVersion = null;
  showStoryboard(false);
  showFootage(false);
  showFinalFilm(false);
  localStorage.removeItem(activeTableKey);
  directorTurns = [];
  storyboardAt = null;
  jumpLatest();
  directorSummary = '';
  compactedTurns = 0;
  clearTimeout(timer);
  localStorage.removeItem(storageKey);
  job = null;
  pendingOrder = null;
  savePending();
  clearSlots();
  releaseSlot(castImage);
  castImage = null;
  sharedDirty = false;
  activePreset = '';
  presetFeedback('');
  $('menu').value = '';
  $('shared').value = '';
  $('name').value = '';
  clearTimeout(estimateTimer);
  estimateSerial++;
  autoGrow();
  $('estimate').hidden = true;
  chatSignature = '';
  showFeedback('');
}
$('new-project').onclick = () => {
  if (historyBlocked() || saveTable() === false) return;
  resetTableView();
  renderProjectOptions();
  render();
  void projects();
};
function openBlankAfterRestart() {
  if (saveTable() === false) throw Error('舊桌尚未保存，先保留目前畫面。');
  resetTableView();
  renderProjectOptions();
  render();
  void projects();
}

/* ---------- 點單規則與一鍵複製給 AI ---------- */
const AI_GUIDE = "你是蕉彌鐵板燒的分鏡助手。把我給的劇情、角色圖綁定及拍攝規格整理成繁體中文拍攝稿。保留故事、角色代號、原台詞和指定片長。只輸出兩個可分開複製的純文字程式碼區塊，標題寫在區塊內。不加 #、*、表格、大綱或解說；不用寫 H3 六欄，蕉彌會轉譯。\n\n第一區塊：【共同設定】\n只寫跨段需要的資料：已指定的全片畫幅與畫風、固定角色、跨段聲線、反覆出現的場景和重要道具。角色有圖時，一行一個「@圖片1＝角色名＝S1」，照原圖和原編號，不自行換圖換角。場景或道具圖用「@圖片N＝名稱」，不給 S 編號。重要角色沒圖時，寫「S編號＝名字」，下一行簡寫外貌與聲音；不要假裝有參考圖。聲線寫基準音色、語速和說話習慣，不把每句情緒鎖死。只出現一次的場景、道具、服裝變化、台詞或運鏡，放在當段 ACT。\n\n第二區塊：【逐鏡稿】\n每個 ACT 是一段生成，段數依劇情或原 ACT 表；5／10／15 秒是每段，不是全片。ACT 連號，用全片累計時間；SHOT 在每個 ACT 從 01 和 00:00 重新開始，鏡頭時間首尾相接，最後一鏡對齊段長。保留我已寫的段長與切點。每段先寫當段的出場角色、場景和必要起始狀態。預設照下方寫「【SHOT 01｜00:00–00:04】」這種標題，不要只寫時間；只有我指定要純 ACT 劇情才省略 SHOT。蕉彌 27B 會轉成 H3 六欄。\n\n只寫能拍到或聽到的事：誰站哪裡、朝誰動、手碰到什麼、對方看見後怎麼反應、鏡頭跟誰。把「很難過」寫成可見的變化，例如他想笑，嘴角卻抖了一下。可以邊走邊說、邊伸手邊抬眼；切在動作中間，下一鏡接同一個動勢，不要做完一動才開始下一動。相鄰 ACT 若是同一場，沿用上一段的站位、動勢、服裝和道具狀態，不重演。只有說話者標台詞，其他人自然聽或反應，不跟著對嘴。語氣、停頓、音效與 BGM 只在對當鏡有用時寫。\n\n格式範例，只學結構，不照抄劇情：\n【逐鏡稿】\nACT01｜00:00–00:10\n出場：S1、S2。場景：雪夜木屋。\n【SHOT 01｜00:00–00:04】\n側面中景。S1 推門，門縫剛透出暖光就切。\n【SHOT 02｜00:04–00:10】\n從屋內接同一次推門。S2 抬眼看見門外的人，眉頭由警覺轉為心疼，伸手示意他進來。\nS2：「快進來。」\n\n下一段是 ACT02｜00:10–00:20，SHOT 從 00:00 重新計時。這只是 10 秒示例；實際照我給的設定。";
function isAiGuide(text) { return text.trim() === AI_GUIDE || (text.startsWith('你是蕉彌鐵板燒的分鏡助手。') && text.includes('格式範例，只學結構')); }
$('open-guide').onclick = () => openSheet('sheet-guide');
let aiGuideFeedbackTimer;
async function copyAiGuide(event) {
  const fromTop = event.currentTarget === $('copy-ai-guide-top');
  const top = $('copy-ai-guide-top');
  const status = $('copy-ai-status');
  const box = $('ai-guide-fallback');
  clearTimeout(aiGuideFeedbackTimer);
  try {
    await navigator.clipboard.writeText(AI_GUIDE);
    status.textContent = '已複製，貼給 AI 吧！';
    top.textContent = '✓ 已複製';
    box.hidden = true;
  } catch {
    top.textContent = '一鍵複製給 AI';
    if (fromTop) openSheet('sheet-guide');
    const scroll = $('sheet-guide');
    scroll.scrollTop = 0;
    box.value = AI_GUIDE;
    box.hidden = false;
    box.focus();
    box.select();
    status.textContent = '無法自動複製，請全選下方文字複製。';
  }
  aiGuideFeedbackTimer = setTimeout(() => { top.textContent = '一鍵複製給 AI'; }, 2200);
}
$('copy-ai-guide').onclick = $('copy-ai-guide-top').onclick = copyAiGuide;

/* ---------- 一鍵重啟（只有本機 5070 有重啟器時才顯示） ---------- */
const instanceKey = 'banana_teppan_instance';
let restartState = {available: false, busy: false}, restarting = false;
async function readHealth() {
  const response = await fetch('api/health', {cache: 'no-store'});
  if (!response.ok) throw Error('HTTP ' + response.status);
  return response.json();
}
function renderRestart() {
  const button = $('restart-kitchen');
  button.hidden = !restartState.available;
  const working = Boolean(job) && !idle.has(job.status);
  button.disabled = restarting || restartState.busy || working || pending;
  button.textContent = restarting ? '重啟中…' : '↻ 重啟丹爐';
  button.title = working || restartState.busy ? '蕉彌還在忙，請先停爐或等這道炒完。'
    : '重啟本機丹爐（ComfyUI 與短片服務）；重啟後會恢復已儲存的對話。';
}
function storyboardPrepMeter() {
  const plan = storyboard?.current;
  const simulation = storyboard?.simulation;
  const stage = job?.status === 'preparing_h3'
    ? {status: job.status, prep: job.h3_prep}
    : !job && plan?.imported_script && plan.preview_job_id ? simulation : null;
  if (!stage) return storyboard?.state === 'writing' && !job ? {label: '蕉彌寫分鏡中', tone: 'active'} : null;
  if (['planning_story', 'preparing_h3', 'running', 'simulating_render'].includes(stage.status)) {
    const done = stage.prep?.completed ?? 0;
    const total = stage.prep?.total ?? plan?.windows?.length;
    return {label: total ? '27B 備稿 ' + done + '/' + total : '27B 備稿中', tone: 'active'};
  }
  if (stage.status === 'simulation_ready') return {label: '六欄已備好', tone: 'ready'};
  if (['error','interrupted','cancelled'].includes(stage.status)) return {label: '27B 備稿未完成', tone: 'error'};
  return null;
}
function renderDirectorMeter() {
  renderChatActivity();
  const meter = $('director-meter');
  meter.hidden = !directorEnabled || job?.status === 'retaking';
  const prep = !directorThinking && storyboardPrepMeter();
  const phase = directorRequestFailed ? 'error' : directorStatus.phase;
  const labels = {idle: '待命', connecting: '送出中', loading: '載入 27B', context: '整理上下文',
    thinking: '推理中', tools: '查資料', releasing: '釋放顯存', ready: '已回覆',
    error: '回覆失敗', offline: '後端未回應'};
  const active = ['connecting', 'loading', 'context', 'thinking', 'tools', 'releasing'].includes(phase);
  meter.dataset.tone = prep?.tone ?? (phase === 'error' || phase === 'offline' ? 'error'
    : active ? 'active' : phase === 'ready' ? 'ready' : 'idle');
  $('director-phase').textContent = prep?.label ?? labels[phase] ?? labels.idle;
  $('director-time').textContent = !prep && active && Number.isInteger(directorStatus.seconds)
    ? directorStatus.seconds + 's' : '';
}

let hardwareLoading = false, hardwareQueueBusy = false;
async function refreshHardware() {
  if (!directorEnabled || hardwareLoading || document.hidden) return;
  const meter = $('hardware-meter');
  const detail = meter.querySelector('.hardware-detail');
  const version = $('build-info');
  if (version.parentNode !== detail) detail.append(version);
  meter.hidden = false;
  hardwareLoading = true;
  let reading;
  try {
    const response = await fetch('api/film/hardware', {cache: 'no-store'});
    if (response.ok) reading = await response.json();
  } catch { /* Show unavailable values below. */ }
  finally { hardwareLoading = false; }
  const gpu = reading?.gpu, queue = reading?.queue;
  const nextBusy = Boolean(queue?.running || queue?.pending);
  if (hardwareQueueBusy !== nextBusy) {
    hardwareQueueBusy = nextBusy;
    renderFootageFooter();
  }
  $('hardware-vram').textContent = gpu
    ? `VRAM ${(gpu.used_mib / 1024).toFixed(1)}/${(gpu.total_mib / 1024).toFixed(1)} GiB` : 'VRAM —';
  $('hardware-heat').textContent = gpu?.temperature_c == null ? '鐵板 —' : `鐵板 ${gpu.temperature_c}°C`;
  $('hardware-queue').textContent = queue ? `佇列 ${queue.running}/${queue.pending}` : '佇列 —';
  $('hardware-gpu').textContent = gpu?.name ?? 'GPU 資料未取得';
  const isDirector = ['loading', 'context', 'thinking', 'tools', 'releasing'].includes(directorStatus.phase);
  const segment = job?.segments?.[job.current - 1];
  const activity = isDirector ? '27B 導演' : job?.status === 'running'
    ? (segment?.status === 'rewriting' ? (job.request?.teppan_h3_27b ? '27B 改寫' : '9B 改寫') : 'H3 生成') : '';
  $('hardware-activity').textContent = [
    activity, queue && `ComfyUI 進行 ${queue.running} · 等待 ${queue.pending}`
  ].filter(Boolean).join(' · ');
}

async function checkRestart() {
  if (restarting) return;
  try {
    const health = await readHealth();
    const wasKnown = directorKnown;
    directorEnabled = health.teppan_chat === true;
    directorKnown = true;
    if (!wasKnown) render();
    void refreshStoryboard();
    void refreshHardware();
    const status = health.teppan_status;
    if (status && (!directorThinking || !['idle', 'ready', 'error'].includes(status.phase))) {
      directorStatus = status;
    }
    const lockChanged = restartState.busy !== Boolean(health.busy);
    restartState = {available: Boolean(health.restart_available), busy: Boolean(health.busy)};
    if (lockChanged) renderFootageFooter();
    if (health.instance) {
      // 丹爐換了一個新的執行個體（重啟過）：這支手機記得的桌不自動打開，預設新開一桌。
      const known = localStorage.getItem(instanceKey);
      if (known && known !== health.instance && !pending && !restoring) {
        openBlankAfterRestart();
      }
      if (!known || known === health.instance || (!pending && !restoring)) {
        localStorage.setItem(instanceKey, health.instance);
      }
    }
  } catch {
    restartState = {available: false, busy: false};
    if (directorEnabled) directorStatus = {phase: 'offline'};
  }
  renderDirectorMeter();
  renderRestart();
}
$('restart-kitchen').onclick = async () => {
  if ($('restart-kitchen').disabled || !window.confirm('重啟丹爐？\n\n會重新啟動本機短片服務與 ComfyUI，大約 1–2 分鐘。重啟後新開一桌，之前的桌都保存著，可從左上「歷史菜單」打開。')) return;
  if (saveTable() === false) return;
  restarting = true;
  renderRestart();
  let before = null;
  try {
    before = (await readHealth()).instance;
    const response = await fetch('api/film/restart', {method: 'POST', headers: {'X-Banana-Control': 'film-restart'}});
    if (!response.ok) throw Error(response.status === 409 ? '蕉彌還在忙，請先停爐。' : 'HTTP ' + response.status);
    showFeedback('丹爐重啟中，好了會開一桌空白的對話…');
    clearTimeout(timer);
    const deadline = Date.now() + 240000;
    while (Date.now() < deadline) {
      await new Promise(resolve => setTimeout(resolve, 2500));
      try {
        const health = await readHealth();
        if (health.instance && health.instance !== before) {
          openBlankAfterRestart();
          localStorage.setItem(instanceKey, health.instance);
          showFeedback('丹爐已重啟，舊桌可以從左上「歷史菜單」打開。');
          return;
        }
      } catch { /* 重啟中連不上是正常的 */ }
    }
    throw Error('等太久了，請看一下電腦上的丹爐視窗。');
  } catch (error) {
    showFeedback('重啟失敗：' + error.message);
  } finally {
    restarting = false;
    renderRestart();
  }
};

// 執行環境預設（Colab：720P、沒有 2K 升頻；5070：照網頁原本的 480P＋升頻）。
async function applyProfileDefaults() {
  let defaults;
  try { defaults = await (await fetch('api/film/defaults', {cache: 'no-store'})).json(); } catch { return; }
  if (tableId || !defaults || typeof defaults !== 'object') return;
  if (defaults.resolution) $('resolution').value = String(defaults.resolution);
  if (defaults.sampling_steps) $('steps').value = String(defaults.sampling_steps);
  if (defaults.upscale_available === false) {
    upscaleAvailable = false;
    $('upscale').checked = false;
    $('upscale').closest('label').hidden = true;
  }
  syncPills();
  render();
}

syncPills();
fetchPresets();
applyProfileDefaults();
checkRestart().finally(() => {
  const active = localStorage.getItem(activeTableKey);
  if (active && storedTables[active]) {
    openTable(active).finally(projects);
    return;
  }
  const saved = localStorage.getItem(storageKey);
  if (saved) {
    restoring = true;
    sync(saved).then(projects);
  } else projects();
  render();
});
window.addEventListener('pagehide', saveTable);
setInterval(checkRestart, 5000);
render();
