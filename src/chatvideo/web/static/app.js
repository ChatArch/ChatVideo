// ChatVideo front end: plain ES module, hash routing, no build step.

const $ = (sel, root = document) => root.querySelector(sel);
const view = $('#view');
const state = { me: null, csrf: null, catalog: null, jobs: new Map(), listeners: new Set() };
const CAP = { t2i: '文生图', i2i: '改图', t2v: '文生视频', i2v: '图生视频', flf2v: '首尾帧', ref2v: '参考图生视频', compose: '合成' };
const STATUS = { queued: ['排队中', 'warn'], submitting: ['提交中', 'blue'], running: ['生成中', 'blue'], downloading: ['保存中', 'blue'], succeeded: ['完成', 'ok'], failed: ['失败', 'bad'], cancelled: ['已取消', ''] };
const HEALTH = { available: ['可用', 'ok'], failed: ['失败', 'bad'], unverified: ['未验证', ''], unconfigured: ['未配置', 'warn'], unintegrated: ['预留', ''] };

// ------------------------------------------------------------------ utils
function h(tag, attrs = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === 'class') el.className = v;
    else if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
    else if (k === 'html') el.innerHTML = v;
    else if (k === 'value' || (k in el && typeof v !== 'string')) el[k] = v;
    else el.setAttribute(k, v === true ? '' : v);
  }
  for (const kid of kids.flat(Infinity)) if (kid !== null && kid !== undefined && kid !== false) el.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
  return el;
}
const esc = (s) => String(s ?? '');
function toast(msg, ms = 3200) { const t = $('#toast'); t.textContent = msg; t.hidden = false; clearTimeout(toast.t); toast.t = setTimeout(() => (t.hidden = true), ms); }
const money = (v) => (v ? `¥${Number(v).toFixed(2)}` : '¥0');
const when = (ts) => { if (!ts) return ''; const d = new Date(ts * 1000); return `${d.getMonth() + 1}/${d.getDate()} ${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`; };
const pill = (text, cls = '') => h('span', { class: `pill ${cls}` }, text);

async function api(path, { method = 'GET', body, form } = {}) {
  const opts = { method, headers: {}, credentials: 'same-origin' };
  if (method !== 'GET') opts.headers['x-csrf-token'] = state.csrf || '';
  if (form) opts.body = form;
  else if (body !== undefined) { opts.headers['content-type'] = 'application/json'; opts.body = JSON.stringify(body); }
  const res = await fetch(path, opts);
  if (res.status === 401) { location.href = `/auth/?next=${encodeURIComponent(location.pathname + location.hash)}`; throw new Error('未登录'); }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(typeof data.detail === 'string' ? data.detail : (data.detail?.[0]?.msg || `HTTP ${res.status}`));
  return data;
}

function mediaEl(asset, { controls = true, thumb = false } = {}) {
  if (!asset) return h('span', { class: 'muted small' }, '—');
  if (asset.kind === 'image' || (thumb && asset.thumb_url)) return h('img', { src: thumb && asset.thumb_url ? asset.thumb_url : asset.url, loading: 'lazy', alt: asset.label || '' });
  if (asset.kind === 'video' || asset.kind === 'final') return h('video', { src: asset.url, controls, preload: 'metadata', playsinline: true, poster: asset.thumb_url || undefined });
  if (asset.kind === 'audio') return h('audio', { src: asset.url, controls: true });
  return h('a', { href: asset.url }, asset.label || '文件');
}

// --------------------------------------------------------------- modal
function openModal(title, body) {
  $('#modal-title').textContent = title;
  const box = $('#modal-body'); box.replaceChildren(body);
  $('#modal').hidden = false;
  return () => ($('#modal').hidden = true);
}
$('#modal').addEventListener('click', (e) => { if (e.target.id === 'modal' || e.target.hasAttribute('data-close')) $('#modal').hidden = true; });

function showAsset(asset) {
  const body = h('div', { class: 'col' }, h('div', { class: 'viewer' }, mediaEl(asset)), h('div', { class: 'muted small' }, '加载详情…'));
  openModal(asset.label || '素材', body);
  api(`/api/assets/${asset.id}`).then((d) => {
    const kv = h('dl', { class: 'kv' },
      h('dt', {}, '类型'), h('dd', {}, d.kind),
      h('dt', {}, '尺寸'), h('dd', {}, d.width ? `${d.width}×${d.height}` : '—'),
      d.duration ? [h('dt', {}, '时长'), h('dd', {}, `${d.duration}s`)] : null,
      h('dt', {}, '生成'), h('dd', {}, d.job ? `${d.job.capability_label} · ${d.job.channel_label} · ${money(d.job.cost)}` : '上传'),
      d.job?.params?.prompt ? [h('dt', {}, '提示词'), h('dd', {}, d.job.params.prompt)] : null,
    );
    const lineage = h('div', { class: 'col' },
      d.inputs_assets.length ? [h('div', { class: 'small muted' }, '由这些素材生成'), h('div', { class: 'row' }, d.inputs_assets.map((a) => h('div', { class: 'slot', onclick: () => showAsset(a) }, mediaEl(a, { thumb: true, controls: false }))))] : null,
      d.used_by.length ? h('div', { class: 'small muted' }, `被 ${d.used_by.length} 个任务使用：${d.used_by.map((j) => j.capability_label).join('、')}`) : null,
    );
    body.replaceChildren(h('div', { class: 'viewer' }, mediaEl(d)), kv, lineage, assetActions(d, () => { $('#modal').hidden = true; }));
  }).catch((e) => toast(e.message));
}

function assetActions(asset, done) {
  const acts = h('div', { class: 'acts row' });
  acts.append(h('a', { class: 'btn sm', href: asset.url, download: '' }, '下载'));
  acts.append(h('button', { class: 'btn sm', onclick: async (e) => { const a = await api(`/api/assets/${asset.id}`, { method: 'PATCH', body: { starred: !asset.starred } }); asset.starred = a.starred; e.target.textContent = a.starred ? '取消收藏' : '收藏'; } }, asset.starred ? '取消收藏' : '收藏'));
  if (asset.kind === 'image') {
    acts.append(h('button', { class: 'btn sm', onclick: () => { done?.(); goVideo({ first: asset }); } }, '做首帧'));
    acts.append(h('button', { class: 'btn sm', onclick: () => { done?.(); goImage({ edit: asset }); } }, '改图'));
  }
  if (asset.kind === 'video') {
    acts.append(h('button', { class: 'btn sm', onclick: async () => { const f = await api(`/api/assets/${asset.id}/frame`, { method: 'POST', body: { which: 'last' } }); toast('已取尾帧，可用作下一段首帧'); done?.(); goVideo({ first: f }); } }, '取尾帧续拍'));
  }
  return acts;
}

// ---------------------------------------------------------- asset picker
function pickAsset({ kind = 'image', title = '选择图片' } = {}) {
  return new Promise((resolve) => {
    const grid = h('div', { class: 'grid' });
    const file = h('input', { type: 'file', accept: kind === 'image' ? 'image/*' : kind === 'audio' ? 'audio/*' : 'video/*', hidden: true });
    let close;
    file.addEventListener('change', async () => {
      if (!file.files[0]) return;
      const form = new FormData(); form.append('file', file.files[0]);
      try { const a = await api('/api/assets', { method: 'POST', form }); close(); resolve(a); } catch (e) { toast(e.message); }
    });
    const body = h('div', { class: 'col' },
      h('div', { class: 'row' }, h('button', { class: 'btn primary', onclick: () => file.click() }, '上传文件'), h('span', { class: 'muted small' }, '或从素材库选择'), file),
      grid);
    close = openModal(title, body);
    api(`/api/assets?kind=${kind}&limit=120`).then((d) => {
      if (!d.assets.length) grid.replaceWith(h('div', { class: 'empty' }, '素材库还没有内容'));
      for (const a of d.assets) grid.append(h('div', { class: 'tile' }, h('div', { class: 'media', onclick: () => { close(); resolve(a); } }, mediaEl(a, { thumb: true, controls: false })), h('div', { class: 'meta' }, h('div', { class: 'label' }, a.label || a.id))));
    });
  });
}

// ------------------------------------------------------------- channels
async function loadCatalog(force = false) {
  if (!state.catalog || force) state.catalog = await api('/api/channels');
  return state.catalog;
}
function channelsFor(cap) { return (state.catalog?.channels || []).filter((c) => c.capabilities.includes(cap)); }

function channelPicker(cap, { multi = false, onchange } = {}) {
  const wrap = h('div', { class: 'col' });
  const selected = new Set();
  const list = channelsFor(cap);
  const usable = list.filter((c) => c.usable);
  const chips = h('div', { class: 'chips' });
  const auto = h('button', { class: 'chip on', type: 'button' }, '自动');
  chips.append(auto);
  const btns = new Map();
  const sync = () => { auto.classList.toggle('on', selected.size === 0); for (const [id, b] of btns) b.classList.toggle('on', selected.has(id)); onchange?.(api_.value()); };
  auto.addEventListener('click', () => { selected.clear(); sync(); });
  for (const c of list) {
    const why = !c.integrated ? '预留' : !c.configured ? '未配置' : !c.usable ? '无权限' : '';
    const b = h('button', { class: 'chip', type: 'button', disabled: !!why, title: [c.note, c.price_note].filter(Boolean).join(' · ') }, c.label, why ? h('span', { class: 'muted' }, ` · ${why}`) : null);
    b.addEventListener('click', () => { if (!multi) selected.clear(); selected.has(c.id) ? selected.delete(c.id) : selected.add(c.id); if (multi && selected.size > 3) selected.delete([...selected][0]); sync(); });
    btns.set(c.id, b); chips.append(b);
  }
  wrap.append(chips);
  if (!usable.length) wrap.append(h('div', { class: 'small muted' }, '这个模式暂时没有可用通道（见“模型通道”页）'));
  const api_ = { el: wrap, value: () => (selected.size ? [...selected] : ['auto']), spec: () => list.find((c) => selected.has(c.id)) || usable[0] || null, set: (ids) => { selected.clear(); ids.forEach((i) => btns.has(i) && selected.add(i)); sync(); } };
  return api_;
}

function paramControls(spec, cap) {
  const box = h('div', { class: 'params' });
  const controls = {};
  for (const p of spec?.params || []) {
    if (p.caps.length && !p.caps.includes(cap)) continue;
    let input;
    if (p.kind === 'select') input = h('select', {}, p.options.map((o) => h('option', { value: o, selected: String(o) === String(p.default) }, String(o))));
    else if (p.kind === 'bool') input = h('input', { type: 'checkbox', checked: !!p.default });
    else input = h('input', { type: p.kind === 'text' ? 'text' : 'number', value: p.default ?? '' });
    controls[p.name] = input;
    box.append(h('label', { class: 'field' }, p.label, input));
  }
  return { el: box, values: () => Object.fromEntries(Object.entries(controls).map(([k, el]) => [k, el.type === 'checkbox' ? el.checked : el.value])) };
}

// ----------------------------------------------------------------- jobs
function jobCard(job, { compact = false } = {}) {
  const [label, cls] = STATUS[job.status] || [job.status, ''];
  const active = ['queued', 'submitting', 'running', 'downloading'].includes(job.status);
  const info = h('div', { class: 'info' },
    h('div', { class: 'row' }, pill(label, cls), h('b', {}, job.capability_label), h('span', { class: 'muted small' }, job.channel_label), h('span', { class: 'muted small grow' }, when(job.created_at)), job.cost ? h('span', { class: 'small muted' }, money(job.cost)) : null),
    job.params?.prompt ? h('div', { class: compact ? 'small muted' : 'small' }, job.params.prompt.slice(0, compact ? 60 : 400)) : null,
    active ? h('div', { class: 'bar' }, h('span', { style: `width:${Math.round((job.progress || 0.03) * 100)}%` })) : null,
    job.error ? h('div', { class: 'err' }, job.error) : null,
    h('div', { class: 'row' },
      active ? h('button', { class: 'btn sm', onclick: () => api(`/api/jobs/${job.id}/cancel`, { method: 'POST' }).catch((e) => toast(e.message)) }, '取消') : null,
      job.status === 'failed' && job.capability !== 'compose' ? h('button', { class: 'btn sm', onclick: () => api(`/api/jobs/${job.id}/retry`, { method: 'POST' }).then(() => toast('已重新排队')).catch((e) => toast(e.message)) }, '重试') : null),
  );
  if (compact) return h('div', { class: 'dock-item' }, info);
  const outs = h('div', { class: 'outs' }, job.output_assets.map((a) => h('div', { class: 'col' }, h('div', { onclick: a.kind === 'image' ? () => showAsset(a) : null, style: 'cursor:pointer' }, mediaEl(a)), assetActions(a))));
  return h('div', { class: 'job', 'data-job': job.id }, h('div', { class: 'col grow' }, info, job.output_assets.length ? outs : null));
}

function onJobs(fn) { state.listeners.add(fn); return () => state.listeners.delete(fn); }
function ingest(jobs) {
  for (const j of jobs) state.jobs.set(j.id, j);
  renderDock();
  for (const fn of state.listeners) fn(jobs);
}
function renderDock() {
  const active = [...state.jobs.values()].filter((j) => ['queued', 'submitting', 'running', 'downloading'].includes(j.status)).sort((a, b) => b.created_at - a.created_at);
  const recentDone = [...state.jobs.values()].filter((j) => !active.includes(j) && j.finished_at && Date.now() / 1000 - j.finished_at < 60);
  const show = [...active, ...recentDone].slice(0, 8);
  $('#dock').hidden = show.length === 0;
  $('#dock-count').textContent = active.length ? `${active.length} 进行中` : '已完成';
  $('#dock-list').replaceChildren(...show.map((j) => jobCard(j, { compact: true })));
}
$('#dock-toggle').addEventListener('click', (e) => { $('#dock').classList.toggle('min'); e.target.textContent = $('#dock').classList.contains('min') ? '展开' : '收起'; });

function connectStream() {
  const es = new EventSource('/api/jobs/stream');
  es.addEventListener('jobs', (e) => { try { ingest(JSON.parse(e.data).jobs); } catch (_) {} });
  es.onerror = () => { es.close(); setTimeout(connectStream, 4000); };
}

function liveJobList(filter, { empty = '还没有任务' } = {}) {
  const box = h('div', { class: 'jobs' });
  const render = () => {
    const items = [...state.jobs.values()].filter(filter).sort((a, b) => b.created_at - a.created_at).slice(0, 30);
    box.replaceChildren(...(items.length ? items.map((j) => jobCard(j)) : [h('div', { class: 'empty' }, empty)]));
  };
  render();
  const off = onJobs(() => { if (!document.body.contains(box)) return off(); render(); });
  return box;
}

async function submitJobs(body) {
  const d = await api('/api/jobs', { method: 'POST', body });
  ingest(d.jobs);
  toast(d.warning ? `部分提交：${d.warning}` : `已提交 ${d.jobs.length} 个任务`);
  return d.jobs;
}

// ------------------------------------------------------------- pages
const routes = {};
let pending = {};
function goVideo(opts) { pending = opts; location.hash = '#/video'; }
function goImage(opts) { pending = opts; location.hash = '#/image'; }

routes.home = async () => {
  const [projects, assets] = await Promise.all([api('/api/projects'), api('/api/assets?limit=12')]);
  const me = state.me;
  return h('div', {},
    h('div', { class: 'head' }, h('div', {}, h('h1', {}, '图像与视频生成'), h('div', { class: 'muted' }, `本月已用 ${money(me.spent_month)} / 预算 ¥${me.budget_month}`)),
      h('div', { class: 'row' }, h('a', { class: 'btn', href: '#/image' }, '生成图片'), h('a', { class: 'btn', href: '#/video' }, '生成视频'), h('a', { class: 'btn primary', href: '#/projects' }, '新建故事板'))),
    h('h2', {}, '进行中'),
    liveJobList((j) => ['queued', 'submitting', 'running', 'downloading'].includes(j.status), { empty: '没有进行中的任务' }),
    h('h2', {}, '最近项目'),
    projects.projects.length ? h('div', { class: 'grid' }, projects.projects.slice(0, 6).map(projectTile)) : h('div', { class: 'empty' }, '还没有故事板项目'),
    h('h2', {}, '最近生成'),
    assets.assets.length ? h('div', { class: 'grid' }, assets.assets.map(assetTile)) : h('div', { class: 'empty' }, '还没有素材'),
  );
};

function assetTile(a) {
  return h('div', { class: 'tile' }, h('div', { class: 'media', onclick: () => showAsset(a) }, mediaEl(a, { thumb: true, controls: false })),
    h('div', { class: 'meta' }, h('div', { class: 'label', title: a.label }, a.label || a.id), h('div', { class: 'row' }, pill(a.kind === 'final' ? '成片' : a.kind === 'image' ? '图片' : a.kind === 'video' ? '视频' : a.kind), a.duration ? h('span', {}, `${a.duration}s`) : null, a.width ? h('span', {}, `${a.width}×${a.height}`) : null)));
}

routes.image = async () => {
  await loadCatalog();
  const init = pending; pending = {};
  let cap = init.edit ? 'i2i' : 't2i';
  let source = init.edit || null;
  const prompt = h('textarea', { placeholder: '描述画面：主体、场景、光线、风格…' });
  const neg = h('input', { type: 'text', placeholder: '不想要的内容（可选）' });
  const area = h('div', { class: 'col' });
  const srcSlot = h('div', {});
  let picker, params;
  const build = () => {
    picker = channelPicker(cap, { multi: true, onchange: () => rebuildParams() });
    area.replaceChildren(h('label', { class: 'field' }, '通道（可多选对比）', picker.el), paramsBox);
    rebuildParams();
    srcSlot.replaceChildren(cap === 'i2i' ? slotEl('原图', source, async () => { source = await pickAsset(); build(); }, () => { source = null; build(); }) : '');
  };
  const paramsBox = h('div', {});
  const rebuildParams = () => { params = paramControls(picker.spec(), cap); paramsBox.replaceChildren(params.el); };
  const tabs = tabBar([['t2i', '文生图'], ['i2i', '改图']], cap, (v) => { cap = v; build(); });
  const submit = h('button', { class: 'btn primary', onclick: async () => {
    if (!prompt.value.trim()) return toast('先写提示词');
    if (cap === 'i2i' && !source) return toast('先选原图');
    submit.disabled = true;
    try {
      await submitJobs({ capability: cap, channels: picker.value(), params: { prompt: prompt.value, negative_prompt: neg.value, ...params.values() }, inputs: source && cap === 'i2i' ? [{ asset_id: source.id, role: 'image' }] : [] });
    } catch (e) { toast(e.message); }
    submit.disabled = false;
  } }, '生成');
  build();
  return h('div', {}, h('div', { class: 'head' }, h('div', {}, h('h1', {}, '图片'), h('div', { class: 'muted' }, '文生图、改图；结果可以直接做视频的首帧或尾帧'))),
    h('div', { class: 'split' },
      h('div', { class: 'card col' }, tabs, srcSlot, h('label', { class: 'field' }, '提示词', prompt), h('label', { class: 'field' }, '反向提示词', neg), area, h('div', { class: 'row' }, submit)),
      h('div', {}, liveJobList((j) => j.capability === 't2i' || j.capability === 'i2i', { empty: '生成的图片会出现在这里' }))));
};

function tabBar(items, current, onpick) {
  const bar = h('div', { class: 'tabs' });
  for (const [v, label] of items) {
    const b = h('button', { class: v === current ? 'on' : '', type: 'button' }, label);
    b.addEventListener('click', () => { [...bar.children].forEach((x) => x.classList.remove('on')); b.classList.add('on'); onpick(v); });
    bar.append(b);
  }
  return bar;
}

function slotEl(label, asset, onpick, onclear) {
  const slot = h('div', { class: 'slot', onclick: onpick }, asset ? mediaEl(asset, { thumb: true, controls: false }) : '+ 选择');
  if (asset && onclear) slot.append(h('button', { class: 'x', onclick: (e) => { e.stopPropagation(); onclear(); } }, '×'));
  return h('div', {}, slot, h('div', { class: 'slot-label' }, label));
}

routes.video = async () => {
  await loadCatalog();
  const init = pending; pending = {};
  let cap = init.first ? 'i2v' : 't2v';
  const frames = { first: init.first || null, last: init.last || null, refs: [] };
  const prompt = h('textarea', { placeholder: '描述动作、镜头运动、氛围…' });
  const neg = h('input', { type: 'text', placeholder: '不想要的内容（可选）' });
  const slots = h('div', { class: 'row' });
  const area = h('div', { class: 'col' });
  const paramsBox = h('div', {});
  let picker, params;
  const renderSlots = () => {
    const parts = [];
    if (cap === 'i2v' || cap === 'flf2v') parts.push(slotEl('首帧', frames.first, async () => { frames.first = await pickAsset({ title: '选择首帧' }); renderSlots(); }, () => { frames.first = null; renderSlots(); }));
    if (cap === 'flf2v') parts.push(h('span', { class: 'link-mark' }, '→'), slotEl('尾帧', frames.last, async () => { frames.last = await pickAsset({ title: '选择尾帧' }); renderSlots(); }, () => { frames.last = null; renderSlots(); }));
    if (cap === 'ref2v') {
      frames.refs.forEach((r, i) => parts.push(slotEl(`参考 ${i + 1}`, r, null, () => { frames.refs.splice(i, 1); renderSlots(); })));
      if (frames.refs.length < 4) parts.push(slotEl('添加参考图', null, async () => { frames.refs.push(await pickAsset({ title: '选择参考图（人物、产品、场景）' })); renderSlots(); }));
    }
    slots.replaceChildren(...parts);
  };
  const build = () => {
    picker = channelPicker(cap, { multi: true, onchange: () => rebuildParams() });
    area.replaceChildren(h('label', { class: 'field' }, '通道（可多选，同一参数并排对比）', picker.el), paramsBox);
    rebuildParams(); renderSlots();
  };
  const rebuildParams = () => { params = paramControls(picker.spec(), cap); paramsBox.replaceChildren(params.el); };
  const tabs = tabBar([['t2v', '文字'], ['i2v', '首帧'], ['flf2v', '首尾帧'], ['ref2v', '参考图']], cap, (v) => { cap = v; build(); });
  const submit = h('button', { class: 'btn primary', onclick: async () => {
    const inputs = [];
    if ((cap === 'i2v' || cap === 'flf2v') && !frames.first) return toast('先选首帧');
    if (cap === 'flf2v' && !frames.last) return toast('先选尾帧');
    if (cap === 'ref2v' && !frames.refs.length) return toast('至少一张参考图');
    if (cap !== 't2v' && cap !== 'ref2v' && frames.first) inputs.push({ asset_id: frames.first.id, role: 'first_frame' });
    if (cap === 'flf2v') inputs.push({ asset_id: frames.last.id, role: 'last_frame' });
    if (cap === 'ref2v') frames.refs.forEach((r) => inputs.push({ asset_id: r.id, role: 'reference' }));
    if (!prompt.value.trim() && cap === 't2v') return toast('先写提示词');
    submit.disabled = true;
    try { await submitJobs({ capability: cap, channels: picker.value(), params: { prompt: prompt.value, negative_prompt: neg.value, ...params.values() }, inputs }); } catch (e) { toast(e.message); }
    submit.disabled = false;
  } }, '生成视频');
  build();
  return h('div', {}, h('div', { class: 'head' }, h('div', {}, h('h1', {}, '视频'), h('div', { class: 'muted' }, '单段生成：文字、首帧、首尾帧或参考图；多选通道可以并排比较'))),
    h('div', { class: 'split' },
      h('div', { class: 'card col' }, tabs, slots, h('label', { class: 'field' }, '提示词', prompt), h('label', { class: 'field' }, '反向提示词', neg), area, h('div', { class: 'row' }, submit, h('span', { class: 'small muted' }, '视频通常需要 1–10 分钟，可以离开页面'))),
      h('div', {}, liveJobList((j) => ['t2v', 'i2v', 'flf2v', 'ref2v'].includes(j.capability), { empty: '生成的视频会出现在这里' }))));
};

function projectTile(p) {
  return h('div', { class: 'tile' }, h('a', { class: 'media', href: `#/project/${p.id}` }, p.cover_url ? h('img', { src: p.cover_url }) : h('span', { class: 'muted' }, '无封面')),
    h('div', { class: 'meta' }, h('a', { class: 'label', href: `#/project/${p.id}` }, p.name), h('div', {}, `${p.shots} 镜 · ${p.clips} 段已生成 · ${p.ratio}`)));
}

routes.projects = async () => {
  const d = await api('/api/projects');
  const name = h('input', { type: 'text', placeholder: '项目名称' });
  const ratio = h('select', {}, ['16:9', '9:16', '1:1', '4:3', '3:4', '21:9'].map((r) => h('option', { value: r }, r)));
  const shots = h('textarea', { placeholder: '每行一个镜头描述（可选，之后也能加）' });
  const create = h('button', { class: 'btn primary', onclick: async () => {
    const p = await api('/api/projects', { method: 'POST', body: { name: name.value || '未命名项目', ratio: ratio.value, shots: shots.value.split('\n').map((s) => s.trim()).filter(Boolean) } });
    location.hash = `#/project/${p.id}`;
  } }, '创建');
  return h('div', {}, h('div', { class: 'head' }, h('div', {}, h('h1', {}, '故事板'), h('div', { class: 'muted' }, '一个项目 = 若干镜头；相邻镜头用首尾帧接起来，最后配音、字幕、合成成片'))),
    h('div', { class: 'card col', style: 'max-width:620px' }, h('div', { class: 'row' }, h('label', { class: 'field grow' }, '名称', name), h('label', { class: 'field' }, '画幅', ratio)), h('label', { class: 'field' }, '镜头', shots), h('div', { class: 'row' }, create)),
    h('h2', {}, '全部项目'),
    d.projects.length ? h('div', { class: 'grid' }, d.projects.map(projectTile)) : h('div', { class: 'empty' }, '还没有项目'));
};

routes.project = async (id) => {
  await loadCatalog();
  const root = h('div', {});
  const load = async () => {
    const p = await api(`/api/projects/${id}`);
    root.replaceChildren(renderProject(p, load));
  };
  await load();
  const off = onJobs((jobs) => { if (!document.body.contains(root)) return off(); if (jobs.some((j) => j.project_id === id && ['succeeded', 'failed'].includes(j.status))) load(); });
  return root;
};

function renderProject(p, reload) {
  const patchShot = (shot, body) => api(`/api/shots/${shot.id}`, { method: 'PATCH', body }).catch((e) => toast(e.message));
  const style = h('input', { type: 'text', value: p.style || '', placeholder: '全片统一风格（附加到每个镜头的提示词）', onchange: (e) => api(`/api/projects/${p.id}`, { method: 'PATCH', body: { style: e.target.value } }) });
  const shotRows = p.shots.map((s, i) => {
    const prompt = h('textarea', { value: s.prompt, rows: 2, placeholder: '这一镜的画面与动作', onchange: (e) => patchShot(s, { prompt: e.target.value }) });
    const narration = h('input', { type: 'text', value: s.narration, placeholder: '旁白 / 字幕（可选）', onchange: (e) => patchShot(s, { narration: e.target.value }) });
    const dur = h('select', { onchange: (e) => patchShot(s, { duration: Number(e.target.value) }) }, [3, 4, 5, 6, 8, 10].map((v) => h('option', { value: v, selected: Number(s.duration) === v }, `${v}s`)));
    const link = h('label', { class: 'small muted row', style: 'gap:4px' }, h('input', { type: 'checkbox', checked: !!s.link_next, onchange: (e) => patchShot(s, { link_next: e.target.checked }) }), '尾帧接下一镜首帧');
    const genKey = h('button', { class: 'btn sm', onclick: () => keyframeDialog(p, s, 'first_asset') }, '生成首帧');
    const pick = (slot) => async () => { const a = await pickAsset({ title: slot === 'first_asset' ? '选择首帧' : '选择尾帧' }); await patchShot(s, { [slot]: a.id }); reload(); };
    const clear = (slot) => async () => { await patchShot(s, { [slot]: null }); reload(); };
    const clipCandidates = p.clips.filter((c) => p.jobs.some((j) => j.shot_id === s.id && (j.outputs || []).includes(c.id)));
    const clipSlot = h('div', {}, h('div', { class: 'slot', style: 'width:220px', onclick: s.clip ? () => showAsset(s.clip) : null }, s.clip ? mediaEl(s.clip, { controls: false, thumb: true }) : '尚未生成'),
      h('div', { class: 'slot-label' }, s.clip ? `片段 ${s.clip.duration || ''}s` : '片段'),
      clipCandidates.length > 1 ? h('select', { class: 'small', onchange: async (e) => { await patchShot(s, { clip_asset: e.target.value }); reload(); } }, clipCandidates.map((c, k) => h('option', { value: c.id, selected: s.clip && c.id === s.clip.id }, `候选 ${k + 1}`))) : null);
    const shotJobs = p.jobs.filter((j) => j.shot_id === s.id && ['queued', 'submitting', 'running', 'downloading'].includes(j.status));
    return h('div', { class: 'shot' },
      h('div', { class: 'num' }, i + 1),
      h('div', { class: 'col' }, prompt, h('div', { class: 'row' }, h('div', { class: 'grow' }, narration), dur), h('div', { class: 'row' }, link, genKey,
        h('button', { class: 'btn sm', onclick: () => genShots(p, [s.id], true) }, s.clip ? '重拍这一镜' : '只拍这一镜'),
        h('button', { class: 'btn sm danger', onclick: async () => { if (confirm('删除这一镜？')) { await api(`/api/shots/${s.id}`, { method: 'DELETE' }); reload(); } } }, '删除'),
        shotJobs.length ? pill(`${shotJobs.length} 个任务进行中`, 'blue') : null)),
      h('div', { class: 'slots' }, slotEl('首帧', s.first, pick('first_asset'), clear('first_asset')), h('span', { class: 'link-mark' }, '→'), slotEl(s.link_next && !s.last ? '尾帧（用下一镜首帧）' : '尾帧', s.last, pick('last_asset'), clear('last_asset')), clipSlot));
  });
  const addShot = h('button', { class: 'btn', onclick: async () => { await api(`/api/projects/${p.id}/shots`, { method: 'POST', body: {} }); reload(); } }, '+ 添加镜头');

  // generation controls
  const vcap = ['t2v', 'i2v', 'flf2v'];
  const chans = [...new Map(vcap.flatMap((c) => channelsFor(c)).map((c) => [c.id, c])).values()].filter((c) => c.usable);
  const chanSel = h('select', {}, h('option', { value: 'auto' }, '自动（按每镜需要的模式选）'), chans.map((c) => h('option', { value: c.id }, `${c.label}（${c.capabilities.filter((x) => vcap.includes(x)).map((x) => CAP[x]).join('/')}）`)));
  const modeSel = h('select', {}, h('option', { value: 'keyframes' }, '按关键帧并行生成'), h('option', { value: 'chain' }, '接力：上一镜尾帧做下一镜首帧'));
  const res = h('select', {}, h('option', { value: '' }, '默认分辨率'), ['480p', '720p', '1080p'].map((r) => h('option', { value: r }, r)));
  async function genShots(project, only, redo = false) {
    try {
      const d = await api(`/api/projects/${project.id}/generate`, { method: 'POST', body: { channel: chanSel.value, mode: modeSel.value, only, redo, params: res.value ? { resolution: res.value } : {} } });
      ingest(d.jobs); toast(`已提交 ${d.jobs.length} 个片段任务`); reload();
    } catch (e) { toast(e.message); }
  }
  const genAll = h('button', { class: 'btn primary', onclick: () => genShots(p, null) }, '生成缺少的片段');
  const regenAll = h('button', { class: 'btn', onclick: () => confirm('重新生成全部片段？会产生费用') && genShots(p, null, true) }, '全部重拍');

  // compose controls
  const trans = h('select', {}, h('option', { value: 'fade' }, '交叉淡化'), h('option', { value: 'cut' }, '硬切'));
  const narr = h('input', { type: 'checkbox', checked: state.me.tts });
  const subs = h('input', { type: 'checkbox', checked: true });
  const voiceSel = h('select', {}, h('option', { value: '' }, '默认声音'));
  if (state.me.tts) api('/api/voices').then((d) => (d.voices || []).forEach((v) => voiceSel.append(h('option', { value: v.id || v.voice || v.name }, v.label || v.name || v.id)))).catch(() => {});
  let music = null;
  const musicBtn = h('button', { class: 'btn sm', onclick: async () => { music = await pickAsset({ kind: 'audio', title: '选择背景音乐' }); musicBtn.textContent = `音乐：${music.label}`; } }, '背景音乐（可选）');
  const compose = h('button', { class: 'btn primary', onclick: async () => {
    try { const j = await api(`/api/projects/${p.id}/compose`, { method: 'POST', body: { transition: trans.value, narration: narr.checked, subtitles: subs.checked, voice: voiceSel.value || null, music_asset: music?.id || null } }); ingest([j]); toast('开始合成'); } catch (e) { toast(e.message); }
  } }, '合成成片');

  const composing = p.jobs.filter((j) => j.capability === 'compose').slice(0, 3);
  return h('div', {},
    h('div', { class: 'head' }, h('div', {}, h('h1', {}, p.name), h('div', { class: 'muted' }, `${p.ratio} · ${p.shots.length} 镜 · ${p.shots.filter((s) => s.clip).length} 段已生成`)),
      h('div', { class: 'row' }, h('a', { class: 'btn', href: '#/projects' }, '返回'), h('button', { class: 'btn danger', onclick: async () => { if (confirm('删除项目？素材会保留在素材库')) { await api(`/api/projects/${p.id}`, { method: 'DELETE' }); location.hash = '#/projects'; } } }, '删除项目'))),
    h('div', { class: 'card col', style: 'margin-bottom:14px' }, h('label', { class: 'field' }, '风格', style)),
    shotRows.length ? shotRows : h('div', { class: 'empty' }, '还没有镜头'),
    h('div', { class: 'row', style: 'margin:6px 0 18px' }, addShot),
    h('div', { class: 'card col' }, h('h3', {}, '生成片段'), h('div', { class: 'row' }, h('label', { class: 'field grow' }, '通道', chanSel), h('label', { class: 'field' }, '方式', modeSel), h('label', { class: 'field' }, '分辨率', res)),
      h('div', { class: 'small muted' }, '有首帧和尾帧的镜头走首尾帧，只有首帧走图生视频，都没有走文生视频；所选通道不支持某镜需要的模式时，这一镜自动换通道。'),
      p.chain ? h('div', { class: 'small' }, pill('接力进行中', 'blue'), ` 还剩 ${p.chain.remaining.length} 镜`) : null,
      h('div', { class: 'row' }, genAll, regenAll)),
    h('div', { class: 'card col', style: 'margin-top:14px' }, h('h3', {}, '合成成片'),
      h('div', { class: 'row' }, h('label', { class: 'field' }, '转场', trans), h('label', { class: 'small row', style: 'gap:4px' }, narr, state.me.tts ? '旁白配音（ChatVoice）' : '旁白配音（ChatVoice 未配置）'), h('label', { class: 'field' }, '声音', voiceSel), h('label', { class: 'small row', style: 'gap:4px' }, subs, '字幕'), musicBtn),
      h('div', { class: 'row' }, compose),
      composing.length ? h('div', { class: 'jobs' }, composing.map((j) => jobCard(j))) : null),
    p.finals.length ? h('div', { class: 'finals' }, h('h2', {}, '成片'), p.finals.map((f) => h('div', { class: 'col', style: 'margin-bottom:16px' }, mediaEl(f), h('div', { class: 'row small muted' }, when(f.created_at), f.duration ? `${f.duration}s` : '', h('a', { class: 'btn sm', href: f.url, download: '' }, '下载'))))) : null,
  );
}

function keyframeDialog(project, shot, slot) {
  const prompt = h('textarea', { value: [shot.prompt, project.style].filter(Boolean).join('，') });
  const picker = channelPicker('t2i');
  const go = h('button', { class: 'btn primary', onclick: async () => {
    try {
      await submitJobs({ capability: 't2i', channels: picker.value(), params: { prompt: prompt.value, ratio: project.ratio, n: 1, _shot_slot: slot }, project_id: project.id, shot_id: shot.id });
      close(); toast('关键帧生成完成后会自动放进这一镜');
    } catch (e) { toast(e.message); }
  } }, '生成');
  const close = openModal('生成关键帧', h('div', { class: 'col' }, h('label', { class: 'field' }, '提示词', prompt), h('label', { class: 'field' }, '通道', picker.el), h('div', { class: 'row' }, go)));
}

routes.library = async () => {
  let kind = '';
  let starred = 0;
  const grid = h('div', { class: 'grid' });
  const load = async () => {
    const d = await api(`/api/assets?limit=300${kind ? `&kind=${kind}` : ''}${starred ? '&starred=1' : ''}`);
    grid.replaceChildren(...(d.assets.length ? d.assets.map(assetTile) : [h('div', { class: 'empty' }, '没有素材')]));
  };
  const upload = h('input', { type: 'file', multiple: true, hidden: true, accept: 'image/*,video/*,audio/*', onchange: async (e) => {
    for (const f of e.target.files) { const form = new FormData(); form.append('file', f); try { await api('/api/assets', { method: 'POST', form }); } catch (err) { toast(err.message); } }
    load();
  } });
  await load();
  return h('div', {}, h('div', { class: 'head' }, h('div', {}, h('h1', {}, '素材库'), h('div', { class: 'muted' }, '所有生成与上传的文件；点开可看由哪些素材生成、被哪些任务使用')),
    h('div', { class: 'row' }, tabBar([['', '全部'], ['image', '图片'], ['video', '片段'], ['final', '成片'], ['audio', '音频']], '', (v) => { kind = v; load(); }),
      h('label', { class: 'small row', style: 'gap:4px' }, h('input', { type: 'checkbox', onchange: (e) => { starred = e.target.checked ? 1 : 0; load(); } }), '只看收藏'),
      h('button', { class: 'btn', onclick: () => upload.click() }, '上传'), upload)), grid);
};

routes.channels = async () => {
  const cat = await loadCatalog(true);
  const byProvider = new Map();
  for (const c of cat.channels) { if (!byProvider.has(c.provider)) byProvider.set(c.provider, []); byProvider.get(c.provider).push(c); }
  const provLabel = Object.fromEntries(cat.providers.map((p) => [p.id, p]));
  const sections = [...byProvider.entries()].map(([pid, list]) => h('div', {},
    h('h2', {}, provLabel[pid]?.label || pid, ' ', provLabel[pid]?.configured ? pill('已配置', 'ok') : pill('未配置', 'warn')),
    h('table', { class: 'table' }, h('thead', {}, h('tr', {}, h('th', {}, '模型'), h('th', {}, '能力'), h('th', {}, '状态'), h('th', {}, '价格（估算）'), h('th', {}, '说明'))),
      h('tbody', {}, list.map((c) => { const [lab, cls] = HEALTH[c.health.state] || [c.health.state, '']; return h('tr', {},
        h('td', {}, h('div', {}, c.label), h('div', { class: 'small muted', style: 'font-family:var(--mono)' }, c.model)),
        h('td', {}, c.capabilities.map((x) => CAP[x]).join('、')),
        h('td', {}, pill(lab, cls), c.health.reason ? h('div', { class: 'small muted' }, c.health.reason) : null),
        h('td', { class: 'small' }, c.price_note || '—'),
        h('td', { class: 'small muted' }, c.note || ''));
      })))));
  let spend = null;
  if (state.me.role === 'owner' || state.me.role === 'admin') {
    try {
      const s = await api('/api/spending');
      spend = h('div', {}, h('h2', {}, '本月花费'), s.month.length ? h('table', { class: 'table' }, h('thead', {}, h('tr', {}, h('th', {}, '用户'), h('th', {}, '通道'), h('th', {}, '任务数'), h('th', {}, '金额'))), h('tbody', {}, s.month.map((r) => h('tr', {}, h('td', {}, r.owner), h('td', {}, r.channel), h('td', {}, r.jobs), h('td', {}, money(r.cost)))))) : h('div', { class: 'empty' }, '本月还没有付费任务'),
        h('div', { class: 'small muted', style: 'margin-top:6px' }, `全站本月 ${money(state.me.spent_total_month)} / 预算 ¥${state.me.budget_total_month}；金额按各家公开价目估算，以账单为准。`));
    } catch (_) {}
  }
  return h('div', {}, h('div', { class: 'head' }, h('div', {}, h('h1', {}, '模型通道'), h('div', { class: 'muted' }, '“可用”只在最近一次真实调用成功后出现；“预留”是已登记、尚未接入的模型；自动路由先走云端接口，再走本地 GPU。'))), spend, sections);
};

// --------------------------------------------------------------- router
async function route() {
  const hash = location.hash.replace(/^#\/?/, '');
  const [name, arg] = hash.split('/');
  const key = name || 'home';
  for (const a of document.querySelectorAll('#nav a')) a.classList.toggle('active', a.dataset.view === (key === 'project' ? 'projects' : key));
  const fn = routes[key] || routes.home;
  view.replaceChildren(h('div', { class: 'muted' }, '加载中…'));
  try { view.replaceChildren(await fn(arg)); } catch (e) { view.replaceChildren(h('div', { class: 'empty' }, `出错了：${e.message}`)); }
  window.scrollTo(0, 0);
}

async function boot() {
  const session = await fetch('/auth/session', { credentials: 'same-origin' }).then((r) => r.json());
  if (!session.authenticated) { location.href = '/auth/?next=/'; return; }
  state.csrf = session.csrf_token;
  state.me = await api('/api/me');
  $('#me').textContent = `${state.me.name !== state.me.id ? state.me.name + ' · ' : ''}${({ owner: '所有者', admin: '管理员', user: '用户' })[state.me.role] || state.me.role} · v${state.me.version}`;
  $('#users-link').hidden = !(state.me.role === 'owner' || state.me.role === 'admin');
  $('#logout').addEventListener('click', async () => { await fetch('/auth/logout', { method: 'POST', headers: { 'x-csrf-token': state.csrf }, credentials: 'same-origin' }); location.href = '/auth/'; });
  $('#theme').addEventListener('click', () => { const cur = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark'; document.documentElement.dataset.theme = cur; localStorage.setItem('chatvideo.theme', cur); });
  const recent = await api('/api/jobs?limit=80');
  ingest(recent.jobs);
  connectStream();
  window.addEventListener('hashchange', route);
  route();
}
boot();
