// Multi-model side-by-side comparison showcase page (#/demos).

const TIER_CLASS = {
  baseline: 'blue',
  recommended: 'ok',
  backup: 'warn',
  experimental: '',
};

function fmtTime(sec) {
  if (sec === null || sec === undefined || sec === '') return '—';
  const n = Number(sec);
  if (!Number.isFinite(n)) return String(sec);
  return n >= 120 ? `${(n / 60).toFixed(1)} min` : `${Math.round(n)}s`;
}

export async function demosPage(initialCaseId, { h, api, toast, pill, openModal }) {
  const data = await api('/api/demos');
  const root = h('div', { class: 'demos col' });

  const header = h(
    'div',
    { class: 'head' },
    h(
      'div',
      {},
      h('h1', {}, data.title || '模型案例对比'),
      h(
        'div',
        { class: 'muted' },
        data.summary || '按相同分镜横向对比开源与商业视频生成模型的画面一致性、动作连贯性、原生音画与推理耗时。'
      )
    ),
    data.hardware
      ? h('div', { class: 'row tight' }, pill(data.hardware, 'blue'), data.updated_at ? pill(data.updated_at) : null)
      : null
  );
  root.append(header);

  if (!data.configured || !data.cases?.length) {
    root.append(
      h(
        'div',
        { class: 'card col demos-empty' },
        h('h3', {}, '尚未加载模型对比案例集'),
        h(
          'p',
          { class: 'muted' },
          '将包含 manifest.json 与对比样片 MP4 的目录配置到 CHATVIDEO_DEMO_DIR（默认 ~/.chatarch/chatvideo/demos）后，刷新页面即可按镜头同步播放与听音对比。'
        )
      )
    );
    return root;
  }

  let activeCase = data.cases.find((c) => c.id === initialCaseId) || data.cases[0];
  let loopEnabled = true;
  let soloClipId = null;
  let playing = false;
  const hiddenModels = new Set();
  let videoMap = new Map(); // clipId -> { video, audioBtn, card }

  const caseTabs = h('div', { class: 'tabs demos-tabs', role: 'tablist', 'aria-label': '对比镜头' });
  const stage = h('div', { class: 'col demos-stage' });
  root.append(caseTabs, stage);

  function pauseAll() {
    for (const { video } of videoMap.values()) {
      try {
        video.pause();
      } catch (_) {}
    }
    playing = false;
  }

  function applyAudioState(statusEl) {
    let activeLabel = '全部静音';
    for (const [id, entry] of videoMap.entries()) {
      const isSolo = soloClipId === id && entry.clip.has_audio;
      entry.video.muted = !isSolo;
      entry.card.classList.toggle('audio-on', isSolo);
      if (entry.audioBtn) {
        entry.audioBtn.classList.toggle('primary', isSolo);
        entry.audioBtn.textContent = isSolo ? '🔊 正在播放音轨' : '🔇 独奏此音轨';
      }
      if (isSolo) activeLabel = entry.clip.label;
    }
    if (statusEl) statusEl.textContent = `当前声音：${activeLabel}`;
  }

  function renderTabs() {
    caseTabs.replaceChildren(
      ...data.cases.map((c) =>
        h(
          'button',
          {
            class: c.id === activeCase.id ? 'on' : '',
            role: 'tab',
            'aria-selected': String(c.id === activeCase.id),
            onclick: () => {
              if (activeCase.id === c.id) return;
              pauseAll();
              activeCase = c;
              soloClipId = null;
              history.replaceState(null, '', '#/demos/' + c.id);
              renderTabs();
              renderCase();
            },
          },
          c.title
        )
      )
    );
  }

  function renderCase() {
    pauseAll();
    videoMap = new Map();
    const c = activeCase;

    // Default solo track: first clip that has native audio (e.g. Kling 4.5 or MiniMax-H3)
    if (!soloClipId || !c.clips.some((x) => x.id === soloClipId && x.has_audio)) {
      const firstAudio = c.clips.find((x) => x.has_audio && !hiddenModels.has(x.model));
      soloClipId = firstAudio ? firstAudio.id : null;
    }

    const playBtn = h('button', { class: 'btn primary' }, '▶ 同步播放全部');
    const restartBtn = h('button', { class: 'btn' }, '↺ 重头同步');
    const muteBtn = h('button', { class: 'btn' }, '🔇 全部静音');
    const loopBtn = h('button', { class: `chip ${loopEnabled ? 'on' : ''}` }, loopEnabled ? '循环：开' : '循环：关');
    const audioStatus = h('span', { class: 'small muted demos-audio-status' }, '');

    function updatePlayBtn() {
      playBtn.textContent = playing ? '⏸ 同步暂停' : '▶ 同步播放全部';
    }

    playBtn.onclick = async () => {
      if (playing) {
        pauseAll();
        updatePlayBtn();
        return;
      }
      const entries = [...videoMap.values()];
      if (!entries.length) return;
      playing = true;
      updatePlayBtn();
      for (const { video } of entries) {
        video.loop = loopEnabled;
        try {
          await video.play();
        } catch (_) {}
      }
    };

    restartBtn.onclick = async () => {
      const entries = [...videoMap.values()];
      for (const { video } of entries) {
        try {
          video.currentTime = 0;
          video.loop = loopEnabled;
        } catch (_) {}
      }
      playing = true;
      updatePlayBtn();
      for (const { video } of entries) {
        try {
          await video.play();
        } catch (_) {}
      }
    };

    muteBtn.onclick = () => {
      soloClipId = null;
      applyAudioState(audioStatus);
    };

    loopBtn.onclick = () => {
      loopEnabled = !loopEnabled;
      loopBtn.classList.toggle('on', loopEnabled);
      loopBtn.textContent = loopEnabled ? '循环：开' : '循环：关';
      for (const { video } of videoMap.values()) video.loop = loopEnabled;
    };

    // Case overview card (storyboard input + dialogue + prompt)
    const inputThumb = c.input_image_url
      ? h(
          'button',
          {
            class: 'demos-source',
            title: '点击放大查看原始分镜首帧',
            onclick: () =>
              openModal(
                `${c.title} · 原始分镜首帧`,
                h('div', { class: 'viewer' }, h('img', { src: c.input_image_url, alt: c.title }))
              ),
          },
          h('img', { src: c.input_image_url, alt: `${c.title} 首帧` }),
          h('span', { class: 'small muted' }, '原始定稿首帧（点击放大）')
        )
      : null;

    const contextCard = h(
      'section',
      { class: 'card demos-context' },
      inputThumb,
      h(
        'div',
        { class: 'col grow' },
        h(
          'div',
          { class: 'row tight' },
          h('h2', { class: 'demos-case-title' }, c.title),
          c.episode ? pill(c.episode) : null,
          c.subtitle ? h('span', { class: 'muted small' }, c.subtitle) : null
        ),
        c.dialogue ? h('div', { class: 'demos-dialogue' }, h('strong', {}, '台词 / 声效：'), c.dialogue) : null,
        c.notes ? h('p', { class: 'muted small' }, c.notes) : null,
        c.prompt
          ? h(
              'details',
              { class: 'demos-prompt' },
              h('summary', {}, '查看统一测试提示词'),
              h('p', { class: 'small mono' }, c.prompt)
            )
          : null
      )
    );

    // Filter chips to show/hide specific models
    const filterRow = h(
      'div',
      { class: 'row tight demos-filters' },
      h('span', { class: 'small muted' }, '筛选模型：'),
      ...c.clips.map((clip) => {
        const active = !hiddenModels.has(clip.model);
        return h(
          'button',
          {
            class: `chip ${active ? 'on' : ''}`,
            onclick: () => {
              if (hiddenModels.has(clip.model)) hiddenModels.delete(clip.model);
              else if (c.clips.length - hiddenModels.size > 1) hiddenModels.add(clip.model);
              else {
                toast('至少保留一个对比模型');
                return;
              }
              renderCase();
            },
          },
          clip.label
        );
      })
    );

    const toolbar = h(
      'section',
      { class: 'card col demos-toolbar' },
      h('div', { class: 'row spread' }, h('div', { class: 'row tight' }, playBtn, restartBtn, muteBtn, loopBtn), audioStatus),
      filterRow
    );

    // Side-by-side comparison grid
    const visibleClips = c.clips.filter((clip) => !hiddenModels.has(clip.model));
    const grid = h('section', { class: 'demos-grid' });

    for (const clip of visibleClips) {
      const video = h('video', {
        src: clip.video_url,
        poster: clip.poster_url || undefined,
        controls: true,
        playsinline: true,
        preload: 'metadata',
        loop: loopEnabled,
        muted: true,
      });

      const audioBtn = clip.has_audio
        ? h(
            'button',
            {
              class: 'btn sm',
              onclick: () => {
                soloClipId = soloClipId === clip.id ? null : clip.id;
                applyAudioState(audioStatus);
              },
            },
            '🔇 独奏此音轨'
          )
        : h('span', { class: 'pill' }, '无声');

      const scorePill =
        clip.score !== null && clip.score !== undefined ? pill(`${Number(clip.score).toFixed(1)} / 10`, clip.score >= 8.0 ? 'ok' : clip.score >= 7.0 ? 'blue' : 'warn') : null;

      const metrics = [
        clip.resolution || null,
        clip.fps ? `${clip.fps}fps` : null,
        clip.duration_s ? `${Number(clip.duration_s).toFixed(1)}s` : null,
        clip.audio_desc || (clip.has_audio ? '含原生音频' : '无声'),
        clip.elapsed_s ? `耗时 ${fmtTime(clip.elapsed_s)}` : null,
        clip.peak_vram_gib ? `峰值 ${clip.peak_vram_gib} GiB` : null,
      ].filter(Boolean);

      const card = h(
        'article',
        { class: 'card demos-card col' },
        h(
          'div',
          { class: 'row spread demos-card-head' },
          h(
            'div',
            { class: 'col', style: 'gap:2px' },
            h('div', { class: 'row tight' }, h('h3', {}, clip.label), clip.badge ? pill(clip.badge, TIER_CLASS[clip.tier] || '') : null),
            clip.license ? h('div', { class: 'small muted' }, clip.license) : null
          ),
          scorePill
        ),
        h('div', { class: 'demos-video-wrap' }, video),
        h(
          'div',
          { class: 'row spread tight' },
          h('div', { class: 'demos-metrics small muted' }, metrics.join(' · ')),
          audioBtn
        ),
        clip.verdict ? h('p', { class: 'small demos-verdict' }, clip.verdict) : null,
        clip.pros?.length || clip.cons?.length
          ? h(
              'div',
              { class: 'demos-notes small' },
              ...(clip.pros || []).map((t) => h('div', { class: 'demos-pro' }, '+ ' + t)),
              ...(clip.cons || []).map((t) => h('div', { class: 'demos-con' }, '− ' + t))
            )
          : null
      );

      videoMap.set(clip.id, { video, audioBtn, card, clip });
      grid.append(card);
    }

    // Compact comparison table
    const table = h(
      'details',
      { class: 'card demos-table-wrap', open: true },
      h('summary', {}, `本镜参数与评分汇总（${visibleClips.length} 组模型）`),
      h(
        'table',
        { class: 'table' },
        h(
          'thead',
          {},
          h(
            'tr',
            {},
            h('th', {}, '模型'),
            h('th', {}, '协议'),
            h('th', {}, '分辨率 / FPS'),
            h('th', {}, '音频'),
            h('th', {}, '单镜耗时'),
            h('th', {}, '峰值显存'),
            h('th', {}, '评分'),
            h('th', {}, '简评')
          )
        ),
        h(
          'tbody',
          {},
          ...visibleClips.map((clip) =>
            h(
              'tr',
              {},
              h('td', {}, h('strong', {}, clip.label)),
              h('td', { class: 'small muted' }, clip.license || '—'),
              h('td', { class: 'mono' }, `${clip.resolution || '—'} · ${clip.fps ? clip.fps + 'fps' : '—'}`),
              h('td', {}, clip.has_audio ? pill(clip.audio_desc || '有声', 'ok') : pill('无声')),
              h('td', { class: 'mono' }, fmtTime(clip.elapsed_s)),
              h('td', { class: 'mono' }, clip.peak_vram_gib ? `${clip.peak_vram_gib} GiB` : '—'),
              h('td', {}, clip.score !== null && clip.score !== undefined ? h('strong', {}, Number(clip.score).toFixed(1)) : '—'),
              h('td', { class: 'small' }, clip.verdict || '—')
            )
          )
        )
      )
    );

    stage.replaceChildren(contextCard, toolbar, grid, table);
    applyAudioState(audioStatus);
  }

  renderTabs();
  renderCase();
  root.dispose = pauseAll;
  return root;
}
