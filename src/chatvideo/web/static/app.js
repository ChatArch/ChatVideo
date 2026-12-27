// ChatVideo front end: plain ES module, hash routing, no build step.

const $ = (sel, root = document) => root.querySelector(sel);
const view = $('#view');
const state = { me: null, csrf: null, catalog: null, jobs: new Map(), listeners: new Set() };
const CAP = { t2v: '文生视频', i2v: '图生视频', flf2v: '首尾帧', ref2v: '参考图生视频', compose: '合成' };
const STATUS = {
  queued: ['排队中', 'warn'],
  submitting: ['提交中', 'blue'],
  running: ['生成中', 'blue'],
  downloading: ['保存中', 'blue'],
  succeeded: ['完成', 'ok'],
  failed: ['失败', 'bad'],
  cancelled: ['已取消', ''],
};
const HEALTH = {
  available: ['可用', 'ok'],
  failed: ['失败', 'bad'],
  unverified: ['未验证', ''],
  unconfigured: ['未配置', 'warn'],
  unintegrated: ['预留', ''],
};

// ------------------------------------------------------------------ utils
function h(tag, attrs = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === 'class') el.className = v;
    else if (k.startsWith('on'))
      el.addEventListener(k.slice(2), (e) => {
        try {
          Promise.resolve(v(e)).catch(report);
        } catch (err) {
          report(err);
        }
      });
    else if (k === 'value' || (k in el && typeof v !== 'string')) el[k] = v;
    else el.setAttribute(k, v === true ? '' : v);
  }
  for (const kid of kids.flat(Infinity))
    if (kid !== null && kid !== undefined && kid !== false) el.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
  return el;
}
const report = (err) => toast(err.message || '操作失败');
function toast(msg, ms = 3200) {
  const t = $('#toast');
  (dialog.open ? dialog : document.body).append(t);
  t.textContent = msg;
  t.hidden = false;
  clearTimeout(toast.t);
  toast.t = setTimeout(() => (t.hidden = true), ms);
}
const money = (v) => (v ? `¥${Number(v).toFixed(2)}` : '¥0');
const when = (ts) => {
  if (!ts) return '';
  const d = new Date(ts * 1000);
  return `${d.getMonth() + 1}/${d.getDate()} ${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
};
const pill = (text, cls = '') => h('span', { class: `pill ${cls}` }, text);

async function api(path, { method = 'GET', body, form } = {}) {
  const opts = { method, headers: {}, credentials: 'same-origin' };
  if (method !== 'GET') opts.headers['x-csrf-token'] = state.csrf || '';
  if (form) opts.body = form;
  else if (body !== undefined) {
    opts.headers['content-type'] = 'application/json';
    opts.body = JSON.stringify(body);
  }
  const res = await fetch(path, opts);
  if (res.status === 401) {
    location.href = `/auth/?next=${encodeURIComponent(location.pathname + location.hash)}`;
    throw new Error('未登录');
  }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(typeof data.detail === 'string' ? data.detail : data.detail?.[0]?.msg || `HTTP ${res.status}`);
  return data;
}

function mediaEl(asset, { controls = true, thumb = false } = {}) {
  if (!asset) return h('span', { class: 'muted small' }, '—');
  if (asset.kind === 'image' || (thumb && asset.thumb_url))
    return h('img', { src: thumb && asset.thumb_url ? asset.thumb_url : asset.url, loading: 'lazy', alt: asset.label || '' });
  if (asset.kind === 'video' || asset.kind === 'final')
    return h('video', { src: asset.url, controls, preload: 'metadata', playsinline: true, poster: asset.thumb_url || undefined });
  if (asset.kind === 'audio') return h('audio', { src: asset.url, controls: true });
  return h('a', { href: asset.url }, asset.label || '文件');
}

// --------------------------------------------------------------- modal

const paths = {
  film: 'M4 4h16v16H4z M4 9h16 M8 4l3 5 M14 4l3 5 M10 12l5 2.5L10 17z',
  collapse: 'M5 4h14q2 0 2 2v12q0 2-2 2H5q-2 0-2-2V6q0-2 2-2 M9 4v16',
  camera: 'M5 5h9q2 0 2 2v10q0 2-2 2H5q-2 0-2-2V7q0-2 2-2 M16 10l6-4v12l-6-4',
  plus: 'M5 12h14M12 5v14',
  close: 'M6 6l12 12M6 18L18 6',
  menu: 'M3 5h18M3 12h18M3 19h18',
  folder: 'M3 5h6l2 3h10v11H3z M3 11h18',
  story: 'M3 5h18v14H3z M9 5v14M15 5v14',
  sliders: 'M3 6h9m4 0h5M3 12h3m4 0h11M3 18h11m4 0h3 M12 4h4v4h-4zM6 10h4v4H6zM14 16h4v4h-4z',
  search: 'M16 16l5 5M17 10a7 7 0 1 1-14 0 7 7 0 0 1 14 0',
  history: 'M3 5v5h5 M3 10a9 9 0 1 1 1 7 M12 7v5l4 2',
  moon: 'M20 15A9 9 0 0 1 9 4a9 9 0 1 0 11 11Z',
  sun: 'M17 12a5 5 0 1 1-10 0 5 5 0 0 1 10 0M12 2v2m10 8h-2M12 22v-2M2 12h2M5 5l1 1 M19 19l-1-1M19 5l-1 1M5 19l1-1',
  play: 'M6 4l14 8-14 8z',
  external: 'M14 4h6v6M20 4L9 15M11 4H4v16h16v-7',
  copy: 'M8 8h12v12H8zM4 16V4h12',
  magic: 'M3 18l13-13 3 3L6 21zM12 9l3 3M5 3v6M2 6h6M18 14v6M15 17h6',
  review: 'M4 4h16q2 0 2 2v10q0 2-2 2H10l-5 4v-4H4q-2 0-2-2V6q0-2 2-2z M10 8l5 3-5 3z',
  compare: 'M3 5h8v14H3z M13 5h8v14h-8z',
  full: 'M9 4H4v5M15 4h5v5M20 15v5h-5M9 20H4v-5',
};
function icon(name) {
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  const path = document.createElementNS(svg.namespaceURI, 'path');
  svg.setAttribute('viewBox', '0 0 24 24');
  svg.setAttribute('aria-hidden', 'true');
  path.setAttribute('d', paths[name]);
  svg.append(path);
  return svg;
}
for (const el of document.querySelectorAll('[data-icon]')) el.prepend(icon(el.dataset.icon));
const external = (href, title) => h('a', { class: 'btn sm', href, target: '_blank', rel: 'noopener noreferrer' }, title, icon('external'));
const outUrl = (s) => (/^https?:\/\//i.test(s) ? s : null);
const dialog = $('#modal');
function closeModal() {
  if (dialog.open) document.body.append($('#toast'));
  dialog.close();
  $('#modal-body').replaceChildren();
}
function openModal(title, body) {
  $('#modal-title').textContent = title;
  $('#modal-body').replaceChildren(body);
  dialog.showModal();
  return closeModal;
}
dialog.addEventListener('cancel', () => {
  $('#modal-body').replaceChildren();
});
dialog.addEventListener('click', (e) => {
  if (e.target === dialog || e.target.closest('[data-close]')) closeModal();
});
function showAsset(asset) {
  const body = h('div', { class: 'col' }, h('div', { class: 'viewer' }, mediaEl(asset)), h('div', { class: 'muted small' }, '加载详情…'));
  openModal(asset.label || '素材', body);
  api(`/api/assets/${asset.id}`)
    .then((d) => {
      const kv = h(
        'dl',
        { class: 'kv' },
        h('dt', {}, '类型'),
        h('dd', {}, d.kind),
        h('dt', {}, '尺寸'),
        h('dd', {}, d.width ? `${d.width}×${d.height}` : '—'),
        d.duration ? [h('dt', {}, '时长'), h('dd', {}, `${d.duration}s`)] : null,
        h('dt', {}, '生成'),
        h('dd', {}, d.job ? `${d.job.capability_label} · ${d.job.channel_label} · ${money(d.job.cost)}` : '上传'),
        d.job?.params?.prompt ? [h('dt', {}, '提示词'), h('dd', {}, d.job.params.prompt)] : null
      );
      const lineage = h(
        'div',
        { class: 'col' },
        d.inputs_assets.length
          ? [
              h('div', { class: 'small muted' }, '由这些素材生成'),
              h(
                'div',
                { class: 'row' },
                d.inputs_assets.map((a) => h('div', { class: 'slot', onclick: () => showAsset(a) }, mediaEl(a, { thumb: true, controls: false })))
              ),
            ]
          : null,
        d.used_by.length
          ? h('div', { class: 'small muted' }, `被 ${d.used_by.length} 个任务使用：${d.used_by.map((j) => j.capability_label).join('、')}`)
          : null
      );
      body.replaceChildren(
        h('div', { class: 'viewer' }, mediaEl(d)),
        kv,
        lineage,
        assetActions(d, () => {
          closeModal();
        })
      );
    })
    .catch((e) => toast(e.message));
}

function reviewLink(a) {
  return h('a', { class: 'btn sm review-link', href: '#/review/' + a.id }, icon('review'), '审片');
}

function assetActions(asset, done) {
  const acts = h('div', { class: 'acts row' });
  acts.append(h('a', { class: 'btn sm', href: asset.url, download: '' }, '下载'));
  acts.append(
    h(
      'button',
      {
        class: 'btn sm',
        onclick: async (e) => {
          const a = await api(`/api/assets/${asset.id}`, { method: 'PATCH', body: { starred: !asset.starred } });
          asset.starred = a.starred;
          e.target.textContent = a.starred ? '取消收藏' : '收藏';
        },
      },
      asset.starred ? '取消收藏' : '收藏'
    )
  );
  if (asset.kind === 'image') {
    acts.append(
      h(
        'button',
        {
          class: 'btn sm',
          onclick: () => {
            done?.();
            goVideo({ first: asset });
          },
        },
        '做首帧'
      )
    );
    if (state.img) acts.append(external(state.img, '打开 ChatImg'));
  }
  if (['video', 'final'].includes(asset.kind)) {
    acts.prepend(reviewLink(asset));
    acts.append(
      h(
        'button',
        {
          class: 'btn sm',
          onclick: async () => {
            const f = await api(`/api/assets/${asset.id}/frame`, { method: 'POST', body: { which: 'last' } });
            toast('已取尾帧，可用作下一段首帧');
            done?.();
            goVideo({ first: f });
          },
        },
        '取尾帧续拍'
      )
    );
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
      const form = new FormData();
      form.append('file', file.files[0]);
      try {
        const a = await api('/api/assets', { method: 'POST', form });
        if (a.kind !== kind) throw new Error('请检查文件类型');
        if (dialog.open && body.isConnected) {
          close();
          resolve(a);
        }
      } catch (e) {
        toast(e.message);
      }
    });
    const body = h(
      'div',
      { class: 'col' },
      h(
        'div',
        { class: 'row' },
        h('button', { class: 'btn primary', onclick: () => file.click() }, '上传文件'),
        h('span', { class: 'muted small' }, '或从素材库选择'),
        file
      ),
      grid
    );
    close = openModal(title, body);
    api(`/api/assets?kind=${kind}&limit=120`)
      .then((d) => {
        if (!d.assets.length) grid.replaceWith(h('div', { class: 'empty' }, '素材库还没有内容'));
        for (const a of d.assets)
          grid.append(
            h(
              'div',
              { class: 'tile' },
              h(
                'button',
                {
                  class: 'media',
                  onclick: () => {
                    close();
                    resolve(a);
                  },
                },
                mediaEl(a, { thumb: true, controls: false })
              ),
              h('div', { class: 'meta' }, h('div', { class: 'label' }, a.label || a.id))
            )
          );
      })
      .catch(report);
  });
}

// ----------------------------------- channels
async function loadCatalog(force = false) {
  if (!state.catalog || force) state.catalog = await api('/api/channels');
  return state.catalog;
}
function channelsFor(cap) {
  return (state.catalog?.channels || []).filter((c) => c.capabilities.includes(cap));
}

const channel = (id) => state.catalog?.channels.find((c) => c.id === id);
function providerName(c) {
  return state.catalog.providers.find((p) => p.id === c.provider)?.label || c.provider;
}
function why(c) {
  if (!c.integrated) return '预留';
  if (!c.configured) return '未配置';
  if (!c.usable) return '无权限';
  return HEALTH[c.health?.state]?.[0] || '未验证';
}
function autoChannel(list) {
  const rank = { api: 0, local: 1, demo: 2 };
  const score = (c) => (rank[c.kind] ?? 3) + (c.health?.state === 'failed' ? 10 : 0);
  return list.filter((c) => c.usable && !c.manual_only).sort((a, b) => score(a) - score(b))[0];
}
function channelPicker(cap, previous, onchange) {
  const list = channelsFor(cap);
  const auto = autoChannel(list);
  const rows = h('div', { class: 'col' });
  const select = () => {
    const s = h(
      'select',
      {
        'aria-label': '选择生成模型',
        onchange: () => {
          redraw();
          onchange();
        },
      },
      h('option', { value: 'auto', disabled: !auto }, auto ? `自动 · ${auto.label}` : '自动 · 无可用通道'),
      list.map((c) => h('option', { value: c.id, disabled: !c.usable }, `${c.label} · ${providerName(c)}${c.usable ? '' : ' · ' + why(c)}`))
    );
    return s;
  };
  const items = [select()];
  items[0].value = list.some((c) => c.id === previous && c.usable) ? previous : 'auto';
  const add = h(
    'button',
    {
      class: 'link',
      onclick: () => {
        const s = select();
        s.options[0].textContent = '请选择对比模型';
        s.value = 'auto';
        items.push(s);
        redraw();
        onchange();
      },
    },
    '＋ 对比模型'
  );
  function values() {
    return items.map((s, i) => (s.value !== 'auto' ? s.value : i === 0 ? auto?.id : null)).filter(Boolean);
  }
  function redraw() {
    rows.replaceChildren(
      ...items.map((s, i) => {
        const other = values().filter((_, k) => i !== k);
        for (const opt of s.options)
          opt.disabled = opt.value === 'auto' ? !auto || !!i || other.includes(auto.id) : !channel(opt.value).usable || other.includes(opt.value);
        return h(
          'div',
          { class: 'row tight' },
          h('div', { class: 'grow' }, s),
          i
            ? h(
                'button',
                {
                  class: 'icon',
                  'aria-label': '移除对比',
                  onclick: () => {
                    items.splice(i, 1);
                    redraw();
                    onchange();
                  },
                },
                icon('close')
              )
            : null
        );
      })
    );
    add.hidden = values().length < items.length || items.length >= 3 || !list.some((c) => c.usable && !values().includes(c.id));
  }
  redraw();
  return {
    el: h('div', { class: 'col' }, h('div', { class: 'row spread' }, h('b', {}, '生成模型'), add), rows),
    values,
    specs: () => values().map(channel),
    complete: () => values().length === items.length,
    selected: () => items[0].value,
  };
}
function paramControls(spec, cap, preset = {}) {
  const box = h('div', { class: 'params' });
  const controls = {};
  for (const p of spec?.params || []) {
    if (p.caps?.length && !p.caps.includes(cap)) continue;
    let input;
    if (p.kind === 'select')
      input = h(
        'select',
        {},
        p.options.map((o) =>
          h(
            'option',
            { value: o, selected: String(o) === String(p.default) },
            String(o) === 'director' ? '导演' : String(o) === 'precision' ? '精准（需企业白名单）' : String(o)
          )
        )
      );
    else if (p.kind === 'bool') input = h('input', { type: 'checkbox', checked: !!p.default });
    else input = h('input', { type: p.kind === 'text' ? 'text' : 'number', value: p.default ?? '' });
    if (preset[p.name] !== undefined) {
      if (input.type === 'checkbox') input.checked = !!preset[p.name];
      else if (p.kind !== 'select' || p.options.some((x) => String(x) === String(preset[p.name]))) input.value = preset[p.name];
    }
    controls[p.name] = input;
    box.append(h('label', { class: 'field' }, p.label, input));
  }
  return {
    el: box,
    values: () => Object.fromEntries(Object.entries(controls).map(([k, el]) => [k, el.type === 'checkbox' ? el.checked : el.value])),
  };
}

const activeJob = (j) => ['queued', 'submitting', 'running', 'downloading'].includes(j.status);
const isFilm = (j) => Object.hasOwn(CAP, j.capability);
const recents = () => [...state.jobs.values()].filter(isFilm).sort((a, b) => b.created_at - a.created_at);
const displayName = (j) => j.params?.prompt?.trim() || (j.capability === 'compose' ? '合成成片' : j.capability_label);
const jobStage = (j) => j.output_assets?.find((a) => ['final', 'video'].includes(a.kind));
function approved(quote) {
  const paid = quote.channels.filter((c) => c.paid);
  if (!paid.length) return true;
  return confirm(
    `将提交 ${quote.channels.length} 个任务，付费通道为\n${paid.map((c) => c.label + ' · 约 ' + money(c.cost)).join('\n')}\n合计预估 ${money(quote.total)}，实际按服务商账单结算。确认生成？`
  );
}
const estimate = (body) => api('/api/jobs/estimate', { method: 'POST', body });
function jobActions(j) {
  const buttons = h('div', { class: 'row tight' });
  if (activeJob(j))
    buttons.append(
      h(
        'button',
        {
          class: 'btn sm danger',
          onclick: async () => {
            if (!confirm('取消此任务？已提交的上游任务可能仍产生费用。')) return;
            ingest([await api(`/api/jobs/${j.id}/cancel`, { method: 'POST' })]);
          },
        },
        '取消任务'
      )
    );
  if (j.status === 'failed' && j.capability !== 'compose')
    buttons.append(
      h(
        'button',
        {
          class: 'btn sm',
          onclick: async (e) => {
            const btn = e.currentTarget;
            btn.disabled = true;
            try {
              const q = await estimate({ capability: j.capability, channels: [j.channel], params: j.params, inputs: j.inputs });
              if (!approved(q)) return;
              const next = await api(`/api/jobs/${j.id}/retry`, { method: 'POST' });
              ingest([next]);
              focusJob(next);
              toast('已加入任务队列');
            } finally {
              btn.disabled = false;
            }
          },
        },
        '重试'
      )
    );
  if (j.project_id) buttons.append(h('a', { class: 'btn sm', href: '#/project/' + j.project_id }, '查看故事板'));
  return buttons;
}
function jobInfo(j) {
  const [label, cls] = STATUS[j.status] || [j.status, ''];
  return h(
    'div',
    { class: 'col info' },
    h(
      'div',
      { class: 'row tight' },
      pill(label, cls),
      h('b', {}, j.capability_label),
      h('span', { class: 'small muted' }, j.channel_label),
      h('span', { class: 'small muted grow' }, when(j.created_at)),
      j.cost ? h('span', { class: 'small' }, '预估 ' + money(j.cost)) : null
    ),
    j.params?.prompt ? h('div', { class: 'prompt-text' }, j.params.prompt) : null,
    activeJob(j) ? h('progress', { max: 1, value: j.progress > 0 ? j.progress : null, 'aria-label': '任务进度' }) : null,
    j.error ? h('div', { class: 'err' }, j.error) : null
  );
}
function jobCard(j) {
  const a = jobStage(j);
  return h(
    'article',
    { class: 'job', 'data-job': j.id },
    a ? h('button', { class: 'thumb', onclick: () => showAsset(a), 'aria-label': '预览视频' }, mediaEl(a, { thumb: true, controls: false })) : null,
    h(
      'div',
      { class: 'col grow' },
      jobInfo(j),
      h(
        'div',
        { class: 'row tight' },
        jobActions(j),
        h('button', { class: 'btn sm', onclick: () => focusJob(j) }, '在工作台查看'),
        a ? h('a', { class: 'btn sm', href: a.url, download: '' }, '下载') : null
      )
    )
  );
}
function onJobs(fn) {
  state.listeners.add(fn);
  return () => state.listeners.delete(fn);
}
function ingest(jobs) {
  for (const j of jobs) state.jobs.set(j.id, j);
  renderRecent();
  for (const fn of state.listeners) fn(jobs);
  if (jobs.some((j) => j.cost || !activeJob(j))) refreshBudget();
}
function renderRecent() {
  const list = recents();
  const total = list.filter(activeJob).length;
  $('#queue-count').textContent = total ? total + ' 进行中' : '任务记录';
  const q = $('#job-search').value.trim().toLowerCase();
  const filtered = list.filter((j) => [displayName(j), j.channel_label, j.capability_label].join(' ').toLowerCase().includes(q));
  $('#recent-list').replaceChildren(
    ...filtered.map((j) => {
      const [label, cls] = STATUS[j.status] || [j.status, ''];
      return h(
        'button',
        { class: 'recent-job' + (state.focus === j.id ? ' current' : ''), onclick: () => focusJob(j), title: displayName(j) },
        h('strong', {}, displayName(j)),
        h('small', {}, when(j.created_at), ' · ', j.channel_label),
        h('span', { class: 'dot ' + cls, title: label, 'aria-label': label })
      );
    })
  );
  if (!filtered.length) $('#recent-list').append(h('p', { class: 'small muted' }, q ? '没有匹配的任务' : '生成后可在这里找回片段'));
}
$('#job-search').oninput = renderRecent;
function focusJob(j) {
  state.focus = j.id;
  renderRecent();
  closeSidebar();
  if (state.studio?.isConnected) {
    state.studio.openJob(j);
    state.studio.scrollIntoView({ block: 'nearest' });
  } else goVideo({});
}
function connectStream() {
  const es = new EventSource('/api/jobs/stream');
  es.addEventListener('jobs', (e) => {
    try {
      ingest(JSON.parse(e.data).jobs);
    } catch (err) {
      report(err);
    }
  });
  es.onopen = () => $('#queue').classList.remove('offline');
  es.onerror = () => {
    $('#queue').classList.add('offline');
    es.close();
    setTimeout(connectStream, 4000);
  };
}
const routes = Object.create(null);
let pending = {};
function goVideo(opts) {
  pending = opts;
  if (location.hash === '#/video') route();
  else location.hash = '#/video';
}
routes.jobs = async () => {
  const data = await api('/api/jobs?limit=200');
  ingest(data.jobs);
  const body = h('div', { class: 'jobs' });
  let status = 'all';
  function render() {
    const jobs = recents().filter((j) => status === 'all' || (status === 'active' ? activeJob(j) : j.status === status));
    body.replaceChildren(...(jobs.length ? jobs.map(jobCard) : [h('div', { class: 'empty' }, '暂无相关任务')]));
  }
  const tabs = tabBar(
    [
      ['all', '全部'],
      ['active', '进行中'],
      ['succeeded', '已完成'],
      ['failed', '失败'],
      ['cancelled', '已取消'],
    ],
    'all',
    (s) => {
      status = s;
      render();
    }
  );
  const off = onJobs(() => (body.isConnected ? render() : off()));
  render();
  return h('div', {}, h('div', { class: 'head' }, h('h1', {}, '任务记录'), tabs), body);
};
function assetTile(a) {
  return h(
    'div',
    { class: 'tile' },
    h(
      'button',
      { class: 'media', 'aria-label': '预览 ' + (a.label || a.kind), onclick: () => showAsset(a) },
      mediaEl(a, { thumb: true, controls: false })
    ),
    h(
      'div',
      { class: 'meta' },
      h('div', { class: 'label', title: a.label }, a.label || a.id),
      h(
        'div',
        { class: 'row' },
        pill(a.kind === 'final' ? '成片' : a.kind === 'image' ? '图片' : a.kind === 'video' ? '视频' : a.kind),
        a.duration ? h('span', {}, `${a.duration}s`) : null,
        a.width ? h('span', {}, `${a.width}×${a.height}`) : null,
        ['video', 'final'].includes(a.kind) ? reviewLink(a) : null
      )
    )
  );
}

function tabBar(items, current, onpick) {
  const bar = h('div', { class: 'tabs' });
  for (const [v, label] of items) {
    const b = h('button', { class: v === current ? 'on' : '', type: 'button' }, label);
    b.addEventListener('click', () => {
      [...bar.children].forEach((x) => x.classList.remove('on'));
      b.classList.add('on');
      onpick(v);
    });
    bar.append(b);
  }
  return bar;
}

function slotEl(label, asset, onpick, onclear) {
  const slot = h(
    'div',
    { class: 'frame-slot' },
    h('button', { class: 'slot', onclick: onpick, 'aria-label': label }, asset ? mediaEl(asset, { thumb: true, controls: false }) : icon('plus')),
    h('span', { class: 'slot-label' }, label)
  );
  if (asset && onclear) slot.append(h('button', { class: 'x', 'aria-label': '清空' + label, onclick: onclear }, icon('close')));
  return slot;
}
const examples = [
  [
    '侧向跟拍',
    '夕阳下，红色列车沿着山间高架桥从左向右驶过。镜头平行跟拍，近处松树快速掠过，远处群山和湖面缓慢后退，车窗映出暖色余晖。二维手绘动画。',
  ],
  ['航拍拉远', '从车窗反射的夕阳开始，镜头缓缓升高并拉远，列车沿石桥穿过群山，松林、湖泊和远处的雪峰依次出现，归鸟飞向画面右上方。'],
  ['固定远景', '镜头固定在湖对岸的松林里，一列亮灯的红色列车穿过石拱桥，前景枝条轻晃。列车驶出画面后，停留一秒，只听见风吹松树和渐远的车轮声。'],
];
async function copyText(text, field) {
  if (!text.trim()) {
    field.focus();
    return toast('请先填写提示词');
  }
  try {
    await navigator.clipboard.writeText(text);
    toast('已复制提示词');
  } catch {
    field.focus();
    field.select();
    toast('已选中提示词，请手动复制');
  }
}
function handoff(prompt) {
  const draft = h('textarea', { rows: 5, value: prompt.value, 'aria-label': '可灵网页提示词', placeholder: '填写后复制到可灵创作台' });
  openModal(
    '使用可灵网页',
    h(
      'div',
      { class: 'col' },
      h('p', {}, '网页使用个人积分（灵感值），与开发者 API 分开计费。复制提示词后，请在可灵官网选择模型和画质，上传所需素材并确认扣点。'),
      draft,
      h(
        'div',
        { class: 'row' },
        h('button', { class: 'btn primary', onclick: () => copyText(draft.value, draft) }, icon('copy'), '复制提示词'),
        external('https://klingai.com/app/', '打开可灵创作台')
      ),
      h('small', { class: 'muted' }, '此处不会提交任务。网页生成的视频下载后可导入素材库。')
    )
  );
}
function preview(prompt) {
  const box = h('section', { class: 'preview col' });
  const screen = h('div', { class: 'screen' });
  const caption = h('div', { class: 'caption col' });
  const top = h('div', { class: 'row spread' });
  const strip = h('div', { class: 'strip' });
  const overlay = h('div', { class: 'preview-controls' });
  const frame = h('div', { class: 'frame' }, screen, overlay);
  const title = h('div', { class: 'row tight' }, icon('camera'), h('h2', {}, '监看'));
  top.append(
    title,
    h(
      'button',
      {
        class: 'link',
        onclick: () => {
          state.focus = null;
          renderRecent();
          sample();
        },
      },
      '示例构图'
    )
  );
  box.append(top, frame, caption, strip);
  let playing = '',
    last = null;
  const sampleImg = h('img', { src: '/static/journey.svg', alt: '列车穿过夕阳下的山间石桥' });
  function sample(i = 0) {
    playing = '';
    last = null;
    screen.replaceChildren(sampleImg);
    overlay.replaceChildren(h('span', {}, '构图示例'), h('span', { class: 'mono' }, '16:9'));
    caption.replaceChildren(
      h(
        'div',
        { class: 'row spread' },
        h('strong', {}, '山间列车'),
        h(
          'button',
          {
            class: 'btn sm',
            onclick: () => {
              prompt.value = examples[i][1];
              prompt.dispatchEvent(new Event('input'));
              prompt.focus();
            },
          },
          icon('magic'),
          '使用提示词'
        )
      ),
      h(
        'div',
        { class: 'row tight' },
        examples.map(([name], k) => h('button', { class: 'chip' + (k === i ? ' on' : ''), onclick: () => sample(k) }, name))
      ),
      h('p', { class: 'muted' }, examples[i][1])
    );
    renderStrip();
  }
  function renderStrip() {
    const items = recents().filter(jobStage).slice(0, 12);
    strip.replaceChildren(
      ...items.map((j) =>
        h(
          'button',
          { class: 'thumb' + (j.id === state.focus ? ' on' : ''), onclick: () => focusJob(j), title: displayName(j), 'aria-label': displayName(j) },
          mediaEl(jobStage(j), { controls: false, thumb: true }),
          h('span', {}, jobStage(j).duration ? Math.round(jobStage(j).duration) + 's' : '预览')
        )
      )
    );
  }
  function show(j) {
    const asset = jobStage(j);
    if (asset && asset.id !== playing) {
      screen.replaceChildren(mediaEl(asset));
      playing = asset.id;
      overlay.replaceChildren();
    } else if (!asset) {
      playing = '';
      overlay.replaceChildren();
      const stateLabel = STATUS[j.status]?.[0] || j.status;
      screen.replaceChildren(
        h(
          'div',
          { class: 'processing col' },
          icon('film'),
          h('strong', {}, stateLabel),
          activeJob(j) ? h('small', {}, '可切换页面，完成后从最近任务打开') : h('small', {}, '没有可预览的片段')
        )
      );
    }
    last = j;
    caption.replaceChildren(
      jobInfo(j),
      h(
        'div',
        { class: 'row tight' },
        jobActions(j),
        j.params?.prompt
          ? h(
              'button',
              {
                class: 'btn sm',
                onclick: () => {
                  prompt.value = j.params.prompt;
                  prompt.dispatchEvent(new Event('input'));
                  prompt.focus();
                },
              },
              icon('copy'),
              '复用提示词'
            )
          : null,
        asset ? h('button', { class: 'btn sm', onclick: () => showAsset(asset) }, icon('full'), '素材详情') : null
      ),
      asset ? assetActions(asset) : ''
    );
    renderStrip();
  }
  box.openJob = show;
  const recent = state.jobs.get(state.focus);
  if (recent) show(recent);
  else sample();
  const off = onJobs((jobs) => {
    if (!box.isConnected) return off();
    if (last && jobs.some((j) => j.id === last.id)) show(state.jobs.get(last.id));
    else renderStrip();
  });
  state.studio = box;
  return box;
}

routes.video = async () => {
  await loadCatalog();
  const init = pending;
  pending = {};
  if (init.first || init.new) state.focus = null;
  const draft = state.draft || {};
  let cap = init.first ? 'i2v' : draft.cap || 't2v';
  const frames = init.first ? { first: init.first, refs: [] } : draft.frames || { refs: [] };
  const prompt = h('textarea', {
    maxLength: 4000,
    rows: 5,
    placeholder: '谁在什么场景中，做什么动作？写下光线、镜头运动和声音…',
    value: draft.prompt || '',
    'aria-label': '提示词',
  });
  const neg = h('input', { type: 'text', maxLength: 4000, placeholder: '希望避免的元素', value: draft.neg || '', 'aria-label': '反向提示词' });
  const counter = h('small', { class: 'muted' });
  const slotBox = h('div', { class: 'row frame-picks' });
  const options = h('div', { class: 'col' });
  const details = h('div', { class: 'col' });
  const submit = h('button', { class: 'btn primary create', onclick: send });
  const rate = h('span', { class: 'muted small', 'aria-live': 'polite' });
  const tabs = tabBar(
    [
      ['t2v', '文字'],
      ['i2v', '首帧'],
      ['flf2v', '首尾帧'],
      ['ref2v', '参考图'],
    ],
    cap,
    (v) => {
      const previous = picker.selected(),
        values = params.values();
      cap = v;
      build(previous, values);
    }
  );
  const handoffBtn = h('button', { class: 'btn web-kling', onclick: () => handoff(prompt) }, '用可灵网页生成', icon('external'));
  const main = h(
    'section',
    { class: 'card editor col' },
    h('div', { class: 'row spread' }, h('h2', {}, '片段设置'), h('a', { href: '#/channels', class: 'small' }, '通道详情')),
    tabs,
    slotBox,
    h(
      'div',
      { class: 'col' },
      h('div', { class: 'row spread' }, h('b', {}, '提示词'), counter),
      prompt,
      h('details', { open: !!draft.neg }, h('summary', {}, '反向提示词'), neg)
    ),
    options,
    details,
    h('div', { class: 'col submit-row' }, rate, submit, handoffBtn)
  );
  let picker,
    params,
    busy = false,
    timer,
    revision = 0;
  function updateDraft() {
    if (!state.draft || state.draft === draft)
      state.draft = Object.assign(draft, { cap, frames, prompt: prompt.value, neg: neg.value, selected: picker.selected(), params: params.values() });
    counter.textContent = prompt.value.length + ' / 4000';
  }
  function maxRefs() {
    return Math.min(10, ...picker.specs().map((s) => s.max_refs || 1));
  }
  function slots() {
    const picks = [];
    for (const [name, label] of [
      ['first', '首帧'],
      ['last', '尾帧'],
    ]) {
      if (!(cap === 'flf2v' || (cap === 'i2v' && name === 'first'))) continue;
      picks.push(
        slotEl(
          label,
          frames[name],
          async () => {
            frames[name] = await pickAsset({ title: '选择' + label });
            slots();
            refresh();
          },
          () => {
            frames[name] = null;
            slots();
            refresh();
          }
        )
      );
    }
    if (cap === 'ref2v') {
      frames.refs.forEach((a, i) =>
        picks.push(
          slotEl(
            '参考图 ' + (i + 1),
            a,
            async () => {
              frames.refs[i] = await pickAsset();
              slots();
              refresh();
            },
            () => {
              frames.refs.splice(i, 1);
              slots();
              refresh();
            }
          )
        )
      );
      if (frames.refs.length < maxRefs())
        picks.push(
          slotEl('添加参考图', null, async () => {
            frames.refs.push(await pickAsset());
            slots();
            refresh();
          })
        );
    }
    slotBox.hidden = !picks.length;
    slotBox.replaceChildren(...picks);
    if (picks.length && state.img) slotBox.append(external(state.img, '前往 ChatImg'));
  }
  function collect() {
    const inputs = [];
    if (!picker.values().length) throw new Error(channelsFor(cap).some((c) => c.usable) ? '请选择模型' : '暂时没有可用通道，可选择可灵网页');
    if (!picker.complete()) throw new Error('请选择对比模型');
    if (cap === 't2v' && !prompt.value.trim()) throw new Error('请填写提示词');
    if (['i2v', 'flf2v'].includes(cap)) {
      if (!frames.first) throw new Error('请选择首帧');
      inputs.push({ asset_id: frames.first.id, role: 'first_frame' });
    }
    if (cap === 'flf2v') {
      if (!frames.last) throw new Error('请选择尾帧');
      inputs.push({ asset_id: frames.last.id, role: 'last_frame' });
    }
    if (cap === 'ref2v') {
      if (!frames.refs.length || frames.refs.length > maxRefs()) throw new Error('当前通道支持 1 至 ' + maxRefs() + ' 张参考图');
      for (const a of frames.refs) inputs.push({ asset_id: a.id, role: 'reference' });
    }
    return {
      channels: picker.values(),
      capability: cap,
      params: { prompt: prompt.value.trim(), negative_prompt: neg.value.trim(), ...params.values() },
      inputs,
    };
  }
  function refresh() {
    updateDraft();
    const rev = ++revision;
    clearTimeout(timer);
    const specs = picker.specs();
    const demo = specs.length && specs.every((s) => s.kind === 'demo');
    submit.replaceChildren(
      icon('play'),
      busy ? '正在提交…' : demo ? '生成演示片段' : specs.length > 1 ? `对比生成 · ${specs.length} 个任务` : '生成视频'
    );
    submit.disabled = true;
    let body;
    try {
      body = collect();
    } catch (e) {
      rate.textContent = e.message;
      return;
    }
    if (busy) return;
    rate.textContent = '正在估价…';
    timer = setTimeout(async () => {
      try {
        const q = await estimate(body);
        if (rev !== revision) return;
        const paid = q.channels.some((c) => c.paid);
        rate.textContent = paid ? `预估 ${money(q.total)} · 确认后按服务商账单计费` : demo ? '仅生成占位片段，不调用 AI' : '不计入付费通道预算';
        submit.disabled = false;
      } catch (e) {
        if (rev === revision) rate.textContent = e.message;
      }
    }, 260);
  }
  async function send() {
    if (busy) return;
    const body = collect();
    busy = true;
    refresh();
    const rev = revision;
    try {
      const q = await estimate(body);
      if (!main.isConnected || rev !== revision || !approved(q)) return;
      body.channels = q.channels.map((c) => c.id);
      if (!body.channels.length) throw new Error('未取得模型报价，请刷新通道');
      const d = await api('/api/jobs', { method: 'POST', body });
      ingest(d.jobs);
      if (main.isConnected && d.jobs.length) focusJob(state.jobs.get(d.jobs[0].id));
      toast(d.warning ? `部分提交：${d.warning}` : `已加入 ${d.jobs.length} 个任务`);
    } finally {
      busy = false;
      refresh();
    }
  }
  function rebuild(preset = {}) {
    const list = picker.specs();
    params = paramControls(list[0], cap, preset);
    params.el.addEventListener('input', refresh);
    details.replaceChildren(
      params.el,
      ...list.map((c) =>
        h(
          'div',
          { class: 'small muted rate' },
          pill(why(c), HEALTH[c.health?.state]?.[1]),
          ' ',
          c.kind === 'demo' ? '演示通道，仅输出占位片段' : c.label + ' · ' + (c.price_note || providerName(c))
        )
      ),
      list.length > 1 ? h('small', { class: 'muted' }, '以首个模型设置为准，其他模型按支持范围调整。') : ''
    );
    slots();
    refresh();
  }
  function build(previous, preset) {
    picker = channelPicker(cap, previous, () => rebuild(params.values()));
    options.replaceChildren(picker.el);
    rebuild(preset);
  }
  prompt.oninput = neg.oninput = refresh;
  build(draft.selected, draft.params);
  return h('div', { class: 'workspace' }, preview(prompt), main);
};

function projectTile(p) {
  return h(
    'div',
    { class: 'tile' },
    h('a', { class: 'media', href: `#/project/${p.id}` }, p.cover_url ? h('img', { src: p.cover_url }) : h('span', { class: 'muted' }, '无封面')),
    h(
      'div',
      { class: 'meta' },
      h('a', { class: 'label', href: `#/project/${p.id}` }, p.name),
      h('div', {}, `${p.shots} 镜 · ${p.clips} 段已生成 · ${p.ratio}`)
    )
  );
}

routes.projects = async () => {
  const d = await api('/api/projects');
  const name = h('input', { type: 'text', placeholder: '项目名称' });
  const ratio = h(
    'select',
    {},
    ['16:9', '9:16', '1:1', '4:3', '3:4', '21:9'].map((r) => h('option', { value: r }, r))
  );
  const shots = h('textarea', {
    rows: 4,
    placeholder: '每行一个镜头，按换行拆分。例：\n列车从远山驶来\n镜头掠过石桥，与车窗平齐\n航拍拉远，展现山谷全景',
  });
  const create = h(
    'button',
    {
      class: 'btn primary',
      onclick: async () => {
        const p = await api('/api/projects', {
          method: 'POST',
          body: {
            name: name.value || '未命名项目',
            ratio: ratio.value,
            shots: shots.value
              .split('\n')
              .map((s) => s.trim())
              .filter(Boolean),
          },
        });
        location.hash = `#/project/${p.id}`;
      },
    },
    '创建'
  );
  return h(
    'div',
    {},
    h('div', { class: 'head' }, h('div', {}, h('h1', {}, '故事板'), h('div', { class: 'muted' }, '把镜头串成片段，再加入旁白、字幕和背景音乐。'))),
    h(
      'div',
      { class: 'card col project-form' },
      h('div', { class: 'row' }, h('label', { class: 'field grow' }, '名称', name), h('label', { class: 'field' }, '画幅', ratio)),
      h('label', { class: 'field' }, '镜头', shots),
      h('div', { class: 'row' }, create)
    ),
    h('h2', {}, '全部项目'),
    d.projects.length ? h('div', { class: 'grid' }, d.projects.map(projectTile)) : h('div', { class: 'empty' }, '还没有项目')
  );
};

routes.project = async (id) => {
  await loadCatalog();
  const root = h('div', {});
  const prefs = {};
  let version = 0;
  const load = async () => {
    const v = ++version;
    const p = await api(`/api/projects/${id}`);
    if (v === version) root.replaceChildren(renderProject(p, load, prefs));
  };
  await load();
  const off = onJobs((jobs) => {
    if (!document.body.contains(root)) return off();
    if (!jobs.some((j) => j.project_id === id && !activeJob(j))) return;
    if (root.contains(document.activeElement)) {
      root.addEventListener(
        'focusout',
        () =>
          setTimeout(() => {
            if (!root.contains(document.activeElement)) load().catch(report);
          }, 300),
        { once: true }
      );
    } else load().catch(report);
  });
  return root;
};

function renderProject(p, reload, prefs) {
  const patchShot = (shot, body) => api(`/api/shots/${shot.id}`, { method: 'PATCH', body }).catch((e) => toast(e.message));
  const style = h('input', {
    type: 'text',
    value: p.style || '',
    placeholder: '全片统一风格（附加到每个镜头的提示词）',
    onchange: (e) => api(`/api/projects/${p.id}`, { method: 'PATCH', body: { style: e.target.value } }),
  });
  const shotRows = p.shots.map((s, i) => {
    const prompt = h('textarea', {
      value: s.prompt,
      rows: 2,
      placeholder: '这一镜的画面与动作',
      onchange: (e) => patchShot(s, { prompt: e.target.value }),
    });
    const narration = h('input', {
      type: 'text',
      value: s.narration,
      placeholder: '旁白 / 字幕（可选）',
      onchange: (e) => patchShot(s, { narration: e.target.value }),
    });
    const dur = h(
      'select',
      { onchange: (e) => patchShot(s, { duration: Number(e.target.value) }) },
      [3, 4, 5, 6, 8, 10].map((v) => h('option', { value: v, selected: Number(s.duration) === v }, `${v}s`))
    );
    const link = h(
      'label',
      { class: 'small muted row', style: 'gap:4px' },
      h('input', { type: 'checkbox', checked: !!s.link_next, onchange: (e) => patchShot(s, { link_next: e.target.checked }) }),
      '尾帧接下一镜首帧'
    );
    const genKey = state.img ? external(state.img, '去 ChatImg 创作') : null;
    const move = async (by) => {
      const order = p.shots.map((x) => x.id);
      [order[i], order[i + by]] = [order[i + by], order[i]];
      await api('/api/projects/' + p.id + '/order', { method: 'POST', body: { order } });
      await reload();
    };
    const pick = (slot) => async () => {
      const a = await pickAsset({ title: slot === 'first_asset' ? '选择首帧' : '选择尾帧' });
      await patchShot(s, { [slot]: a.id });
      reload();
    };
    const clear = (slot) => async () => {
      await patchShot(s, { [slot]: null });
      reload();
    };
    const clipCandidates = p.clips.filter((c) => p.jobs.some((j) => j.shot_id === s.id && (j.outputs || []).includes(c.id)));
    const importClip = async () => {
      const clip = await pickAsset({ kind: 'video', title: '选择视频片段' });
      await patchShot(s, { clip_asset: clip.id });
      await reload();
    };
    const clipSlot = h(
      'div',
      { class: 'frame-slot' },
      h(
        'button',
        { class: 'slot', onclick: s.clip ? () => showAsset(s.clip) : importClip },
        s.clip ? mediaEl(s.clip, { controls: false, thumb: true }) : '＋ 导入视频'
      ),
      s.clip ? h('button', { class: 'link small', onclick: importClip }, '替换片段') : null,
      h('div', { class: 'slot-label' }, s.clip ? `片段 ${s.clip.duration || ''}s` : '片段'),
      clipCandidates.length > 1
        ? h(
            'select',
            {
              class: 'small',
              onchange: async (e) => {
                await patchShot(s, { clip_asset: e.target.value });
                reload();
              },
            },
            clipCandidates.map((c, k) => h('option', { value: c.id, selected: s.clip && c.id === s.clip.id }, `候选 ${k + 1}`))
          )
        : null
    );
    const shotJobs = p.jobs.filter((j) => j.shot_id === s.id && ['queued', 'submitting', 'running', 'downloading'].includes(j.status));
    return h(
      'div',
      { class: 'shot' },
      h(
        'div',
        { class: 'num' },
        String(i + 1).padStart(2, '0'),
        h('button', { class: 'icon', disabled: i === 0, 'aria-label': '镜头上移', onclick: () => move(-1) }, '↑'),
        h('button', { class: 'icon', disabled: i === p.shots.length - 1, 'aria-label': '镜头下移', onclick: () => move(1) }, '↓')
      ),
      h(
        'div',
        { class: 'col' },
        prompt,
        h('div', { class: 'row' }, h('div', { class: 'grow' }, narration), dur),
        h(
          'div',
          { class: 'row' },
          link,
          genKey,
          h('button', { class: 'btn sm', onclick: () => genShots(p, [s.id], true) }, s.clip ? '重拍这一镜' : '只拍这一镜'),
          h(
            'button',
            {
              class: 'btn sm danger',
              onclick: async () => {
                if (confirm('删除这一镜？')) {
                  await api(`/api/shots/${s.id}`, { method: 'DELETE' });
                  reload();
                }
              },
            },
            '删除'
          ),
          shotJobs.length ? pill(`${shotJobs.length} 个任务进行中`, 'blue') : null
        )
      ),
      h(
        'div',
        { class: 'slots' },
        slotEl('首帧', s.first, pick('first_asset'), clear('first_asset')),
        h('span', { class: 'link-mark' }, '→'),
        slotEl(s.link_next && !s.last ? '尾帧（用下一镜首帧）' : '尾帧', s.last, pick('last_asset'), clear('last_asset')),
        clipSlot
      )
    );
  });
  const addShot = h(
    'button',
    {
      class: 'btn',
      onclick: async () => {
        await api(`/api/projects/${p.id}/shots`, { method: 'POST', body: {} });
        reload();
      },
    },
    '+ 添加镜头'
  );

  // generation controls
  const vcap = ['t2v', 'i2v', 'flf2v'];
  const chans = [...new Map(vcap.flatMap((c) => channelsFor(c)).map((c) => [c.id, c])).values()].filter((c) => c.usable);
  const chanSel = h(
    'select',
    {},
    h('option', { value: 'auto' }, '自动（按每镜需要的模式选）'),
    chans.map((c) =>
      h(
        'option',
        { value: c.id },
        `${c.label}（${c.capabilities
          .filter((x) => vcap.includes(x))
          .map((x) => CAP[x])
          .join('/')}）`
      )
    )
  );
  const modeSel = h(
    'select',
    {},
    h('option', { value: 'keyframes' }, '按关键帧并行生成'),
    h('option', { value: 'chain' }, '接力：上一镜尾帧做下一镜首帧')
  );
  const res = h('select');
  function remember(sel, key) {
    if (prefs[key] && [...sel.options].some((o) => o.value === prefs[key])) sel.value = prefs[key];
    sel.onchange = () => {
      prefs[key] = sel.value;
    };
  }
  remember(chanSel, 'channel');
  remember(modeSel, 'mode');
  const explain = h('div', { class: 'small muted' });
  function renderRes() {
    const spec = channel(chanSel.value);
    const sizes = spec?.params.find((x) => x.name === 'resolution')?.options || [];
    res.replaceChildren(h('option', { value: '' }, '默认分辨率'), ...sizes.map((r) => h('option', { value: r }, r)));
    remember(res, 'res');
    explain.textContent = spec
      ? spec.label + ' · ' + (spec.price_note || (spec.kind === 'demo' ? '演示片段，不调用 AI' : '按所选模型计费'))
      : '自动选择可能使用付费云端，按各镜头所需模式路由。';
  }
  renderRes();
  chanSel.addEventListener('change', renderRes);
  let sending = false;
  async function genShots(project, only, redo = false) {
    if (sending) return;
    const spec = channel(chanSel.value);
    const count = only?.length || p.shots.filter((s) => redo || !s.clip).length;
    if (!count) return toast('没有需要生成的镜头');
    if (
      (!spec || spec.paid || redo) &&
      !confirm(
        `将${redo ? '重拍' : '生成'} ${count} 个镜头。\n${explain.textContent}\n${!spec || spec.paid ? '可能产生费用，以实际账单为准。' : ''}确认继续？`
      )
    )
      return;
    sending = true;
    try {
      const d = await api(`/api/projects/${project.id}/generate`, {
        method: 'POST',
        body: { channel: chanSel.value, mode: modeSel.value, only, redo, params: res.value ? { resolution: res.value } : {} },
      });
      ingest(d.jobs);
      toast(`已提交 ${d.jobs.length} 个片段任务`);
      await reload();
    } catch (e) {
      toast(e.message);
    } finally {
      sending = false;
    }
  }
  const genAll = h('button', { class: 'btn primary', onclick: () => genShots(p, null) }, '生成缺少的片段');
  const regenAll = h('button', { class: 'btn', onclick: () => genShots(p, null, true) }, '全部重拍');

  // compose controls
  const trans = h('select', {}, h('option', { value: 'fade' }, '交叉淡化'), h('option', { value: 'cut' }, '硬切'));
  const narr = h('input', {
    type: 'checkbox',
    checked: !!prefs.narr && state.me.tts,
    disabled: !state.me.tts,
    onchange: (e) => (prefs.narr = e.target.checked),
  });
  const subs = h('input', { type: 'checkbox', checked: prefs.subs ?? true, onchange: (e) => (prefs.subs = e.target.checked) });
  remember(trans, 'transition');
  const voiceSel = h('select', {}, h('option', { value: '' }, '默认声音'));
  if (state.me.tts)
    api('/api/voices')
      .then((d) =>
        (d.voices || []).forEach((v) =>
          voiceSel.append(
            h('option', { value: v.id || v.voice || v.name, selected: (v.id || v.voice || v.name) === prefs.voice }, v.label || v.name || v.id)
          )
        )
      )
      .catch(() => {});
  voiceSel.onchange = () => (prefs.voice = voiceSel.value);
  let music = prefs.music || null;
  const musicBtn = h(
    'button',
    {
      class: 'btn sm',
      onclick: async () => {
        music = await pickAsset({ kind: 'audio', title: '选择背景音乐' });
        prefs.music = music;
        musicBtn.textContent = `音乐：${music.label}`;
      },
    },
    music ? '音乐：' + music.label : '背景音乐（可选）'
  );
  const compose = h(
    'button',
    {
      class: 'btn primary',
      onclick: async () => {
        if (narr.checked && !confirm('确认调用 ChatVoice 合成旁白？可能消耗语音额度。')) return;
        compose.disabled = true;
        try {
          const j = await api(`/api/projects/${p.id}/compose`, {
            method: 'POST',
            body: {
              transition: trans.value,
              narration: narr.checked,
              subtitles: subs.checked,
              voice: voiceSel.value || null,
              music_asset: music?.id || null,
            },
          });
          ingest([j]);
          toast('开始合成');
        } catch (e) {
          toast(e.message);
        } finally {
          compose.disabled = false;
        }
      },
    },
    '合成成片'
  );

  const composing = p.jobs.filter((j) => j.capability === 'compose').slice(0, 3);
  return h(
    'div',
    {},
    h(
      'div',
      { class: 'head' },
      h(
        'div',
        {},
        h('h1', {}, p.name),
        h('div', { class: 'muted' }, `${p.ratio} · ${p.shots.length} 镜 · ${p.shots.filter((s) => s.clip).length} 段已生成`)
      ),
      h(
        'div',
        { class: 'row' },
        h('a', { class: 'btn', href: '#/projects' }, '返回'),
        h(
          'button',
          {
            class: 'btn danger',
            onclick: async () => {
              if (confirm('删除项目？素材会保留在素材库')) {
                await api(`/api/projects/${p.id}`, { method: 'DELETE' });
                location.hash = '#/projects';
              }
            },
          },
          '删除项目'
        )
      )
    ),
    h('div', { class: 'card col', style: 'margin-bottom:14px' }, h('label', { class: 'field' }, '风格', style)),
    shotRows.length ? shotRows : h('div', { class: 'empty' }, '还没有镜头'),
    h('div', { class: 'row', style: 'margin:6px 0 18px' }, addShot),
    h(
      'div',
      { class: 'card col' },
      h('h3', {}, '生成片段'),
      h(
        'div',
        { class: 'row' },
        h('label', { class: 'field grow' }, '通道', chanSel),
        h('label', { class: 'field' }, '方式', modeSel),
        h('label', { class: 'field' }, '分辨率', res)
      ),
      h('div', { class: 'small muted' }, '同时选择首尾帧生成过渡，只选首帧生成动画，未选首帧则按文字生成。请确认所选模型支持所有镜头。'),
      explain,
      p.chain ? h('div', { class: 'small' }, pill('接力进行中', 'blue'), ` 还剩 ${p.chain.remaining.length} 镜`) : null,
      h('div', { class: 'row' }, genAll, regenAll)
    ),
    h(
      'div',
      { class: 'card col', style: 'margin-top:14px' },
      h('h3', {}, '合成成片'),
      h(
        'div',
        { class: 'row' },
        h('label', { class: 'field' }, '转场', trans),
        h('label', { class: 'small row', style: 'gap:4px' }, narr, state.me.tts ? '旁白配音（ChatVoice）' : '旁白配音（ChatVoice 未配置）'),
        h('label', { class: 'field' }, '声音', voiceSel),
        h('label', { class: 'small row', style: 'gap:4px' }, subs, '字幕'),
        musicBtn
      ),
      h('div', { class: 'row' }, compose),
      composing.length
        ? h(
            'div',
            { class: 'jobs' },
            composing.map((j) => jobCard(j))
          )
        : null
    ),
    p.finals.length
      ? h(
          'div',
          { class: 'finals' },
          h('h2', {}, '成片'),
          p.finals.map((f) =>
            h(
              'div',
              { class: 'col', style: 'margin-bottom:16px' },
              mediaEl(f),
              h(
                'div',
                { class: 'row small muted' },
                when(f.created_at),
                f.duration ? `${f.duration}s` : '',
                reviewLink(f),
                h('a', { class: 'btn sm', href: f.url, download: '' }, '下载')
              )
            )
          )
        )
      : null
  );
}

routes.library = async () => {
  let kind = '';
  let starred = 0;
  const grid = h('div', { class: 'grid' });
  const load = async () => {
    const d = await api(`/api/assets?limit=300${kind ? `&kind=${kind}` : ''}${starred ? '&starred=1' : ''}`);
    grid.replaceChildren(...(d.assets.length ? d.assets.map(assetTile) : [h('div', { class: 'empty' }, '没有素材')]));
  };
  const upload = h('input', {
    type: 'file',
    multiple: true,
    hidden: true,
    accept: 'image/*,video/*,audio/*',
    onchange: async (e) => {
      for (const f of e.target.files) {
        const form = new FormData();
        form.append('file', f);
        try {
          await api('/api/assets', { method: 'POST', form });
        } catch (err) {
          toast(err.message);
        }
      }
      load();
    },
  });
  await load();
  return h(
    'div',
    {},
    h(
      'div',
      { class: 'head' },
      h('div', {}, h('h1', {}, '素材库'), h('div', { class: 'muted' }, '点击查看文件来源和使用记录')),
      h(
        'div',
        { class: 'row' },
        tabBar(
          [
            ['', '全部'],
            ['image', '图片'],
            ['video', '片段'],
            ['final', '成片'],
            ['audio', '音频'],
          ],
          '',
          (v) => {
            kind = v;
            load();
          }
        ),
        h(
          'label',
          { class: 'small row', style: 'gap:4px' },
          h('input', {
            type: 'checkbox',
            onchange: (e) => {
              starred = e.target.checked ? 1 : 0;
              load();
            },
          }),
          '只看收藏'
        ),
        h('button', { class: 'btn', onclick: () => upload.click() }, '上传'),
        upload
      )
    ),
    grid
  );
};

routes.channels = async () => {
  const cat = await loadCatalog(true);
  const byProvider = new Map();
  for (const c of cat.channels) {
    if (!byProvider.has(c.provider)) byProvider.set(c.provider, []);
    byProvider.get(c.provider).push(c);
  }
  const provLabel = Object.fromEntries(cat.providers.map((p) => [p.id, p]));
  const sections = [...byProvider.entries()].map(([pid, list]) =>
    h(
      'div',
      {},
      h('h2', {}, provLabel[pid]?.label || pid, ' ', provLabel[pid]?.configured ? pill('已配置', 'ok') : pill('未配置', 'warn')),
      h(
        'table',
        { class: 'table' },
        h('thead', {}, h('tr', {}, h('th', {}, '模型'), h('th', {}, '能力'), h('th', {}, '状态'), h('th', {}, '价格（估算）'), h('th', {}, '说明'))),
        h(
          'tbody',
          {},
          list.map((c) => {
            const [lab, cls] = HEALTH[c.health.state] || [c.health.state, ''];
            return h(
              'tr',
              {},
              h('td', {}, h('div', {}, c.label), h('div', { class: 'small muted', style: 'font-family:var(--mono)' }, c.model)),
              h('td', {}, c.capabilities.map((x) => CAP[x]).join('、')),
              h(
                'td',
                {},
                pill(lab, cls),
                c.integrated && c.configured && !c.usable ? pill('无权限', 'warn') : null,
                c.manual_only ? pill('手动选择') : null,
                c.paid ? pill('付费') : null,
                c.health.reason ? h('div', { class: 'small muted' }, c.health.reason) : null
              ),
              h('td', { class: 'small' }, c.price_note || '—'),
              h('td', { class: 'small muted' }, c.note || '')
            );
          })
        )
      )
    )
  );
  let spend = null;
  if (state.me.role === 'owner' || state.me.role === 'admin') {
    try {
      const s = await api('/api/spending');
      spend = h(
        'div',
        {},
        h('h2', {}, '本月花费'),
        s.month.length
          ? h(
              'table',
              { class: 'table' },
              h('thead', {}, h('tr', {}, h('th', {}, '用户'), h('th', {}, '通道'), h('th', {}, '任务数'), h('th', {}, '金额'))),
              h(
                'tbody',
                {},
                s.month.map((r) => h('tr', {}, h('td', {}, r.owner), h('td', {}, r.channel), h('td', {}, r.jobs), h('td', {}, money(r.cost))))
              )
            )
          : h('div', { class: 'empty' }, '本月还没有付费任务'),
        h(
          'div',
          { class: 'small muted', style: 'margin-top:6px' },
          `全站本月 ${money(state.me.spent_total_month)} / 预算 ¥${state.me.budget_total_month}。金额按各家公开价目估算，以账单为准。`
        )
      );
    } catch (_) {}
  }
  return h(
    'div',
    {},
    h(
      'div',
      { class: 'head' },
      h(
        'div',
        {},
        h('h1', {}, '模型通道'),
        h('div', { class: 'muted' }, '“可用”表示最近一次调用成功。“预留”表示尚未接入。自动选择优先使用云端接口。')
      )
    ),
    h(
      'div',
      { class: 'card col' },
      h(
        'div',
        { class: 'row spread' },
        h('b', {}, '个人用量 · 本月'),
        pill(state.me.can_pay ? '允许付费调用' : '仅免费通道', state.me.can_pay ? 'blue' : '')
      ),
      h('div', {}, money(state.me.spent_month) + ' / ' + money(state.me.budget_month)),
      h('div', { class: 'small muted' }, '个人积分（灵感值）与开发者 API 余额独立。可灵网页版的消费不计入本工作台。'),
      h(
        'div',
        { class: 'row tight' },
        external('https://klingai.com/app/', '可灵网页版'),
        external('https://klingai.com/document-api/pricing/base/video', '可灵 API 价格')
      )
    ),
    spend,
    sections
  );
};

// --------------------------------------------------------------- router
routes.review = async (id) => {
  const [{reviewPage}, {recordingEditor}] = await Promise.all([import('./review.js'), import('./recording.js')]);
  return reviewPage(id, { h, api, toast, icon, report, recordingEditor });
};
routes.demos = async (id) => {
  const { demosPage } = await import('./demos.js');
  return demosPage(id, { h, api, toast, icon, report, pill, openModal });
};
const sections = { review: '视频审片', demos: '模型案例', video: '视频创作', project: '故事板', projects: '故事板', library: '素材库', channels: '模型通道', jobs: '任务记录' };
let routeId = 0;
async function route() {
  const current = ++routeId;
  view.firstElementChild?.dispose?.();
  html.classList.remove('reviewing');
  const [name, arg] = location.hash.replace(/^#\/?/, '').split('/');
  const key = routes[name] ? name : 'video';
  const label = sections[key];
  closeModal();
  closeSidebar();
  document.title = label + ' · ChatVideo';
  $('#crumb').textContent = label;
  for (const a of document.querySelectorAll('#nav a')) {
    const same = a.dataset.view === (key === 'project' ? 'projects' : key);
    a.classList.toggle('active', same);
    if (same) a.setAttribute('aria-current', 'page');
    else a.removeAttribute('aria-current');
  }
  view.replaceChildren(h('div', { class: 'muted' }, '加载中…'));
  try {
    const root = await routes[key](arg);
    if (current !== routeId) {
      root.dispose?.();
      return;
    }
    html.classList.toggle('reviewing', root.classList.contains('rv'));
    view.replaceChildren(root);
    root.mounted?.();
    renderRecent();
  } catch (e) {
    if (current === routeId) problem(e);
  }
  view.scrollTo(0, 0);
}
function problem(e) {
  view.replaceChildren(h('div', { class: 'col empty' }, e.message, h('button', { class: 'link', onclick: () => location.reload() }, '重新加载')));
}
const html = document.documentElement;
const mobile = matchMedia('(max-width: 1080px)');
function rememberUi(name, value) {
  try {
    localStorage.setItem('chatvideo.' + name, value);
  } catch {}
}
function closeSidebar() {
  html.classList.remove('drawer');
}
$('#collapse').onclick = () => {
  if (mobile.matches) closeSidebar();
  else {
    html.classList.add('collapsed');
    rememberUi('sidebar', 'closed');
  }
};
$('#toggle').onclick = () => {
  if (mobile.matches) {
    html.classList.add('drawer');
    $('#collapse').focus();
  } else {
    html.classList.remove('collapsed');
    rememberUi('sidebar', 'open');
  }
};
$('#scrim').onclick = closeSidebar;
$('#sidebar').addEventListener('click', (e) => {
  if (e.target.closest('a')) closeSidebar();
});
mobile.addEventListener('change', closeSidebar);
document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape' && !dialog.open) closeSidebar();
});
function dark() {
  return html.dataset.theme ? html.dataset.theme === 'dark' : matchMedia('(prefers-color-scheme: dark)').matches;
}
function themeIcon() {
  $('#theme').replaceChildren(icon(dark() ? 'sun' : 'moon'));
}
themeIcon();
$('#theme').onclick = () => {
  html.dataset.theme = dark() ? 'light' : 'dark';
  rememberUi('theme', html.dataset.theme);
  themeIcon();
};
function showBudget(me) {
  $('#budget').textContent = `本月 ${money(me.spent_month)} / ${money(me.budget_month)}`;
}
let budgetTimer;
function refreshBudget() {
  clearTimeout(budgetTimer);
  budgetTimer = setTimeout(async () => {
    try {
      state.me = await api('/api/me');
      showBudget(state.me);
    } catch (err) {
      report(err);
    }
  }, 450);
}
async function boot() {
  const session = await fetch('/auth/session', { credentials: 'same-origin' }).then((r) => r.json());
  if (!session.authenticated) {
    location.href = '/auth/?next=' + encodeURIComponent(location.pathname + location.search + location.hash);
    return;
  }
  state.csrf = session.csrf_token;
  const me = (state.me = await api('/api/me'));
  state.img = outUrl(me.chatimg_url);
  const voice = outUrl(me.chatvoice_url);
  const products = $('#products');
  if (state.img || voice) {
    if (state.img) products.append(external(state.img, '图片'));
    products.append(h('a', { href: '#/video', 'aria-current': 'page' }, '视频'));
    if (voice) products.append(external(voice, '语音'));
    products.hidden = false;
  }
  $('#account-name').textContent = me.name || me.id;
  $('#avatar').textContent = (me.name || me.id).slice(0, 1).toUpperCase();
  $('#me').textContent = ({ owner: '所有者', admin: '管理员', user: '用户' }[me.role] || me.role) + ' · v' + me.version;
  showBudget(me);
  $('#users-link').hidden = !['owner', 'admin'].includes(me.role);
  $('#logout').onclick = async () => {
    const res = await fetch('/auth/logout', { method: 'POST', headers: { 'x-csrf-token': state.csrf }, credentials: 'same-origin' });
    if (res.ok) location.href = '/auth/';
    else toast('退出失败，请重试');
  };
  $('#new').onclick = () => {
    if (
      (state.draft?.prompt || state.draft?.neg || state.draft?.frames.first || state.draft?.frames.last || state.draft?.frames.refs.length) &&
      !confirm('清空当前片段的设置和提示词？已生成的视频仍保留在素材库。')
    )
      return;
    state.draft = null;
    goVideo({ new: true });
  };
  const deep = location.pathname.match(/^\/review\/([\w-]+)$/);
  if (deep) history.replaceState(null, '', '/' + location.search + (location.hash || '#/review/' + deep[1]));
  const deepDemo = location.pathname.match(/^\/demos(?:\/([\w-]+))?$/);
  if (deepDemo) history.replaceState(null, '', '/' + location.search + (location.hash || (deepDemo[1] ? '#/demos/' + deepDemo[1] : '#/demos')));
  const recent = await api('/api/jobs?limit=80');
  ingest(recent.jobs);
  connectStream();
  window.addEventListener('hashchange', route);
  await route();
}
boot().catch(problem);
