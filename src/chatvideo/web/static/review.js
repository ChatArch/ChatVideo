// Private frame notes, ink and optional replacement takes. The movie stays untouched.
const two = v => String(v).padStart(2, '0');
function clock(seconds, fine = false) {
  const t = Math.max(0, Math.floor(seconds * 1000 + 0.01));
  return (t >= 3600000 ? two(Math.floor(t / 3600000)) + ':' : '') + two(Math.floor(t / 60000) % 60) +
    ':' + two(Math.floor(t / 1000) % 60) + (fine ? '.' + String(t % 1000).padStart(3, '0') : '');
}

function paint(canvas, strokes) {
  const { width, height } = canvas, c = canvas.getContext('2d');
  c.clearRect(0, 0, width, height);
  c.lineWidth = Math.max(2, width / 360);
  c.lineCap = c.lineJoin = 'round';
  c.shadowColor = '#0007';
  c.shadowBlur = width / 600;
  for (const {color, points} of strokes) {
    c.beginPath();
    c.strokeStyle = color;
    for (const [x, y] of points) c.lineTo(x * width, y * height);
    if (points.length===1) c.lineTo(points[0][0]*width+0.1,points[0][1]*height);
    c.stroke();
  }
}

function download(blob, name) {
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 30000);
}

export async function reviewPage(id, { h, api, toast, icon, report, episode, recordingEditor }) {
  const files = episode ? [episode.asset] : (await Promise.all(['final', 'video'].map(kind => api('/api/assets?kind=' + kind + '&limit=200'))))
    .flatMap(r => r.assets).sort((a, b) => b.created_at - a.created_at);
  if (!id) id = files[0]?.id;
  if (!id) return h('div', {class:'empty col'}, '还没有可以审片的视频', h('a', {href:'#/library'}, '去素材库上传'));
  if (!/^[\w-]+$/.test(id)) throw Error('找不到该视频');
  const path = episode ? '/api/episode' : '/api/assets/' + id;
  const [asset, response] = await Promise.all([episode?.asset || api(path), api(path + '/markers')]);
  if (!files.some(a => a.id === id)) files.unshift(asset);
  const project = !episode && asset.project_id ? await api('/api/projects/' + encodeURIComponent(asset.project_id)).catch(() => null) : null;
  const meta = episode?.review || project?.settings?.review;
  function rows(key) {
    if (meta?.asset_id !== id || !Array.isArray(meta[key])) return [];
    return meta[key].filter(r => r && Number.isFinite(r.start) && r.start >= 0).sort((a,b) => a.start - b.start);
  }
  const cues = rows('cues'), chapters = rows('chapters');
  const name = asset.label || '未命名视频';
  const root = h('article', {class:'rv'});
  const button = (text, onclick, title, extra='') => h('button', {type:'button', class:'rv-btn '+extra, onclick, title, 'aria-label':title}, text);
  const video = h('video', {src:asset.url, playsinline:true, preload:'auto', poster:asset.thumb_url || null, 'aria-label':name});
  const ink = h('canvas', {class:'rv-ink', hidden:true, 'aria-label':'用鼠标或手指圈画问题'});
  const display = h('div', {class:'rv-image'}, video, ink);
  const pin = h('div', {class:'rv-pin',hidden:true});
  const stage = h('div', {class:'rv-stage'}, pin, display);
  const rail = h('div', {class:'rv-track'});
  const slider = h('input', {class:'rv-scrub',type:'range',min:'0',max:'1',step:'0.001',value:'0','aria-label':'视频进度'});
  const timeline = h('div', {class:'rv-line'}, rail, slider);
  const segmentList = h('div', {class:'rv-segments'});
  const list = h('div', {class:'rv-list'});
  const tabs = h('div', {class:'rv-tabs'});
  const editor = h('div', {class:'rv-editor',hidden:true});
  const right = h('aside', {class:'rv-side'}, tabs, editor, list);
  const time = h('span', {class:'rv-time'}), chapter = h('strong');
  const controller = new AbortController();
  let markers = response.markers, draft, busy = false, color = '#FF5145', strokes = [];
  let tab = markers.length || !cues.length ? 'markers' : 'cues', filter = 'all', active = null;
  let currentChapter = -1, currentCue = -1, raf, pointer;
  const fps = Number(asset.fps) > 0 ? Number(asset.fps) : 25;
  const length = () => Number.isFinite(video.duration) ? video.duration : Number(asset.duration) || 1;
  const position = () => Math.min(Math.max(0, length()-1/fps), Math.floor(video.currentTime*fps+0.0001)/fps);
  const imageAt = t => path+'/frame.jpg?time_ms='+Math.round(t*1000)+'&width=192';
  function ready() {
    if (video.readyState >= 2 && !video.seeking && video.videoWidth) return true;
    toast('正在读取这一帧，请稍候');
    return false;
  }
  function endEdit() {
    if (busy) return false;
    draft?.recording?.dispose();
    draft = null;
    pointer = null;
    editor.hidden = ink.hidden = true;
    editor.replaceChildren();
    root.classList.remove('rv-editing');
    return true;
  }
  function leaveEdit() {
    if (!draft) return true;
    if (busy) return false;
    if ((draft.dirty || draft.recording?.isBusy()) && !confirm('放弃未保存的修改和录音？')) return false;
    return endEdit();
  }
  function jump(t, pause = true) {
    if (!leaveEdit()) return;
    if (pause) video.pause();
    video.currentTime = Math.max(0, Math.min(length()-0.001, t));
    update();
  }
  function toggle() {
    if (!leaveEdit()) return;
    if (video.paused) video.play().catch(report);
    else video.pause();
  }
  function step(by) {
    const frame = Math.round(position()*fps)+by;
    jump((frame+0.01)/fps);
  }
  function capture() {
    video.pause();
    if (!ready()) return;
    const c = h('canvas',{width:video.videoWidth,height:video.videoHeight});
    const ctx = c.getContext('2d');
    ctx.drawImage(video,0,0);
    if (!ink.hidden) ctx.drawImage(ink,0,0);
    return c;
  }
  function screenshot() {
    const frame = capture();
    if (!frame) return;
    const file = name + '-' + clock(draft ? draft.time_ms/1000 : position(),true).replaceAll(':','-') + '.png';
    frame.toBlob(blob => blob ? download(blob,file) : toast('截图失败'));
  }
  const compare = button('对比', () => {
    if (!pin.hidden) {
      pin.hidden = true;
      pin.replaceChildren();
      compare.textContent = '对比';
      return;
    }
    const frame = capture();
    if (!frame) return;
    pin.replaceChildren(frame,h('span',{},'参照  '+clock(position(),true)));
    pin.hidden = false;
    compare.textContent = '关闭对比';
    toast('已固定当前帧，跳到其他时间即可对照');
  }, '固定当前帧，和其他时间的画面对比');
  function drawTimeline() {
    const at = seconds => 'left:'+ Math.min(100,100*seconds/length())+'%';
    rail.replaceChildren(...chapters.slice(1).map(ch => h('i',{style:at(ch.start)})),
      ...markers.map(m => h('button',{class:'rv-dot'+(m.resolved?' fixed':''),style:at(m.time_ms/1000),
        onclick:()=>openMarker(m),title:clock(m.time_ms/1000,true)+' '+(m.note || (m.recording ? '录音' : '截图标记')), 'aria-label':'标记 '+clock(m.time_ms/1000,true)})));
    slider.max = length();
  }
  function update() {
    const t = video.currentTime;
    slider.value = t;
    timeline.style.setProperty('--progress',100*t/length()+'%');
    time.textContent = clock(t,true)+' / '+clock(length());
    let k = -1;
    chapters.forEach((c,i)=>{ if (c.start<=t+.001) k=i; });
    if (k !== currentChapter) {
      currentChapter = k;
      chapter.textContent = chapters[k]?.title || '';
      Array.from(segmentList.children).forEach((el,i)=>el.classList.toggle('on',i===k));
      const el = segmentList.children[k];
      if (el && segmentList.clientHeight < segmentList.scrollHeight)
        segmentList.scrollTop = el.offsetTop - segmentList.clientHeight/2 + el.clientHeight/2;
      else if (el) segmentList.scrollLeft = el.offsetLeft - 10;
    }
    const next = cues.findIndex(c=>c.start<=t && t<c.end);
    if (tab==='cues' && currentCue!==next) {
      currentCue=next;
      Array.from(list.children).forEach((el,i)=>el.classList.toggle('on',i===next));
      const el = list.children[next];
      if (el) list.scrollTop = el.offsetTop - list.clientHeight/3;
    }
  }
  function tick() {
    update();
    if (!video.paused && root.isConnected) raf = requestAnimationFrame(tick);
  }
  const play = button(icon('play'),toggle,'播放 / 暂停（空格）','rv-play');
  video.onclick=toggle;
  function fitInk() {
    if (!video.videoWidth || !display.clientWidth) return;
    const scale=Math.min(display.clientWidth/video.videoWidth, display.clientHeight/video.videoHeight);
    ink.style.width=video.videoWidth*scale+'px';
    ink.style.height=video.videoHeight*scale+'px';
  }
  const observer=new ResizeObserver(fitInk);
  video.onloadedmetadata=()=>{
    fitInk();
    display.style.aspectRatio=video.videoWidth+'/'+video.videoHeight;
    drawTimeline();
    update();
  };
  video.onerror=()=>toast('视频载入失败，请检查素材或重新登录');
  video.onplay=()=>{
    play.replaceChildren(h('span',{class:'rv-pause'}));
    cancelAnimationFrame(raf);
    tick();
  };
  video.onpause=()=>{play.replaceChildren(icon('play'));update();};
  video.onseeked=update;
  slider.oninput=()=>jump(+slider.value,false);
  const rate=h('select',{'aria-label':'播放速度',onchange:e=>video.playbackRate=+e.target.value},
    [.25,.5,.75,1,1.25,1.5,2].map(v=>h('option',{value:v,selected:v===1},v+'×')));
  const sound=button('静音',()=>{
    video.muted=!video.muted;
    sound.textContent=video.muted?'开声':'静音';
  },'切换静音');
  const full=button(icon('full'),()=>document.fullscreenElement ? document.exitFullscreen() :
    (stage.parentElement.requestFullscreen ? stage.parentElement.requestFullscreen() : video.webkitEnterFullscreen?.()),'全屏');
  const start=button([icon('plus'),'标记'],()=>mark(),'标记当前帧（M）','rv-primary');
  const shot=button([icon('camera'),'截图'],screenshot,'下载当前帧 PNG（S）');
  const controls=h('div',{class:'rv-controls'},
    button('−5',()=>jump(video.currentTime-5),'后退 5 秒（←）','rv-skip'),
    button('‹│',()=>step(-1),'上一帧（,）','rv-step'), play,
    button('│›',()=>step(1),'下一帧（.）','rv-step'),
    button('+5',()=>jump(video.currentTime+5),'前进 5 秒（→）','rv-skip'),
    time,h('div',{class:'rv-spacer'}),rate,sound,full);
  const stageBox=h('section',{class:'rv-viewer'},h('div',{class:'rv-player'},stage,timeline,controls),
    h('div',{class:'rv-actions'},chapter,h('div',{class:'rv-spacer'}),compare,shot,start),
    h('div',{class:'rv-keys'},'空格 播放 / 暂停　 ← →  跳转 5 秒　 , .  逐帧　 M 标记　 S 截图'));


  const markerButton = button('标记',()=>switchTab('markers'));
  const cueButton = button('台词',()=>switchTab('cues'));
  tabs.append(markerButton);
  if (cues.length) tabs.append(cueButton);

  function switchTab(key) {
    if (!leaveEdit()) return;
    tab=key;
    renderList();
  }
  function renderList() {
    markerButton.textContent='标记  '+markers.length;
    cueButton.textContent='台词  '+cues.length;
    markerButton.classList.toggle('on',tab==='markers');
    cueButton.classList.toggle('on',tab==='cues');
    currentCue=-1;
    list.replaceChildren();
    if (tab==='cues') {
      for (const c of cues) list.append(h('button',{class:'rv-cue',onclick:()=>jump(c.start)},
        h('time',{},clock(c.start)), h('div',{},h('strong',{},c.zh),h('small',{lang:'ja'},c.ja))));
      update();
      return;
    }
    if (!markers.length) {
      list.append(h('div',{class:'rv-empty'},icon('review'),h('strong',{},'还没有标记'),
        h('p',{},recordingEditor ? '暂停到有问题的画面，按 M 写备注、录音或圈画。' : '暂停到有问题的画面，按 M 写备注或圈画。')));
      return;
    }
    list.append(h('div',{class:'rv-filter'},[['all','全部'],['todo','待处理'],['done','已处理']].map(([key,text])=>
      button(text,()=>{filter=key;renderList();},null,filter===key?'on':''))));
    const visible=markers.filter(m=>filter==='all'||(filter==='done')===!!m.resolved);
    if (!visible.length) list.append(h('p',{class:'rv-empty'},'暂无相关标记'));
    for (const m of visible) {
      const t=m.time_ms/1000;
      const img=h('img',{src:imageAt(t),alt:'',loading:'lazy'});
      const sketch=h('canvas',{width:320,height:Math.round(320*(asset.height||9)/(asset.width||16))});
      paint(sketch,m.drawing || []);
      const card=h('button',{class:'rv-note'+(active===m.id?' on':''),onclick:()=>openMarker(m)},
        h('span',{class:'rv-shot'},img,sketch),
        h('span',{},h('span',{class:'rv-stamp'},h('time',{},clock(t,true)),
          h('small',{class:m.resolved?'resolved':''},m.resolved?'已处理':'待处理')),
        m.recording ? h('span',{class:'rv-rec-badge'},'录音 · '+(m.recording.duration_ms/1000).toFixed(1)+' 秒') : null,
        m.note || !m.recording ? h('strong',{},m.note || (m.drawing?.length ? '画面圈注' : '截图标记')) : null));
      list.append(card);
    }
  }
  function openMarker(m) {
    if (!leaveEdit()) return;
    video.pause();
    video.currentTime=Math.min(length()-.001,m.time_ms/1000+.0001);
    mark(m);
  }

  function cueAt(ms) {
    // A paused marker is snapped down to the video's frame grid. A cue
    // selected from the dialogue list may start part-way through that frame.
    const frameEnd=ms+1000/fps;
    return cues.find(c => Math.round(c.start*1000)===ms) ||
      cues.find(c => c.start*1000>ms && c.start*1000<frameEnd && c.end>c.start) ||
      cues.find(c => c.start*1000<=ms && ms<c.end*1000);
  }

  function mark(m) {
    if (!leaveEdit()) return;
    video.pause();
    if (!m && !ready()) return;
    active=m?.id;
    draft={time_ms:m?.time_ms ?? Math.round(position()*1000), dirty:false};
    strokes=structuredClone(m?.drawing || []);
    ink.width=video.videoWidth || asset.width || 1280;
    ink.height=video.videoHeight || asset.height || 720;
    ink.hidden=false;
    fitInk();
    paint(ink,strokes);
    const note=h('textarea',{maxLength:4000,rows:3,placeholder:recordingEditor ? '写下修改意见，或直接录下替换台词…' : '写下修改意见…',
      value:m?.note || '', 'aria-label':'标记备注',oninput:()=>draft.dirty=true});
    const resolved=h('input',{type:'checkbox',checked:!!m?.resolved,onchange:()=>draft.dirty=true});
    const palette=h('div',{class:'rv-palette'});
    function colors() {
      palette.replaceChildren(...[['#FF5145','红'],['#FFDA32','黄'],['#42D9FF','蓝'],['#FFFFFF','白']].map(([v,n])=>
        h('button',{class:color===v?'on':'',title:n+'色画笔','aria-label':n+'色画笔',
          style:'background:'+v,onclick:()=>{ color=v; colors(); }})));
    }
    colors();
    const cancel=()=>{if (leaveEdit()) {active=null;renderList();}};
    const save = button('保存标记',()=>commit(false),'保存标记（⌘ / Ctrl + Enter）','rv-primary');
    const recording = draft.recording = recordingEditor?.({
      h, marker:m, path, stamp:clock(draft.time_ms/1000,true),
      cue:cueAt(draft.time_ms),
      onChange:()=>{ draft.dirty=true; },
      onLock:value=>{ save.disabled=busy || value; }
    });
    async function commit(remove) {
      if (busy || !draft) return;
      if (recording?.isBusy()) return toast('请先停止录音，等待处理完成');
      if (remove && !confirm('删除这条标记及其圈画和录音？')) return;
      busy=true;
      save.disabled=true;
      recording?.setLocked(true);
      note.disabled=resolved.disabled=true;
      try {
        const body={time_ms:draft.time_ms,note:note.value.trim(),drawing:strokes,resolved:resolved.checked};
        if (!remove && recording) body.recording=await recording.value();
        const url=path+'/markers'+(m?'/'+m.id:'')+(body.recording?'?recording=1':'');
        const data=await api(url,{method:remove?'DELETE':m?'PATCH':'POST',body:remove?undefined:body});
        markers=markers.filter(row=>row.id!==m?.id);
        if (!remove) markers.push(data);
        markers.sort((a,b)=>a.time_ms-b.time_ms);
        active=remove?null:data.id;
        busy=false;
        endEdit();
        filter='all';
        drawTimeline();
        renderList();
        const selected=list.querySelector('.rv-note.on');
        if (selected) list.scrollTop=selected.offsetTop-55;
        toast(remove?'已删除标记':data.recording?'已保存标记和录音':'已保存标记和当前帧');
      } finally {
        busy=false;
        save.disabled=note.disabled=resolved.disabled=false;
        recording?.setLocked(false);
      }
    }
    note.onkeydown=e=>{
      if (e.key==='Enter' && (e.ctrlKey||e.metaKey) && !e.isComposing) {
        e.preventDefault();
        commit(false).catch(report);
      }
    };
    tab='markers';
    renderList();
    root.classList.add('rv-editing');
    editor.hidden=false;
    editor.replaceChildren(
      h('div',{class:'rv-inline'},h('strong',{},m?'编辑标记':'新建标记'),h('time',{},clock(draft.time_ms/1000,true)),
        h('div',{class:'rv-spacer'}),button('取消',cancel)),
      h('div',{class:'rv-inline rv-pen'},palette,h('span',{},'在画面上圈画'),h('div',{class:'rv-spacer'}),
        button('撤销',()=>{if (!busy && strokes.pop()){draft.dirty=true;paint(ink,strokes);}})),
      note, recording?.panel,
      h('div',{class:'rv-inline'},h('label',{},resolved,' 已处理'), h('div',{class:'rv-spacer'}),
        m?button('删除',()=>commit(true),'删除标记','rv-delete'):null,save)
    );
    if (matchMedia('(min-width:900px)').matches) { editor.scrollTop=0; note.focus({preventScroll:true}); }
    else editor.scrollIntoView({block:'nearest'});
  }

  function draw(e) {
    if (!draft || busy || e.pointerId!==pointer) return;
    const rect=ink.getBoundingClientRect();
    const norm=x=>Math.max(0,Math.min(1,Math.round(x*10000)/10000));
    const x=norm((e.clientX-rect.left)/rect.width),y=norm((e.clientY-rect.top)/rect.height);
    if (strokes.reduce((n,s)=>n+s.points.length,0)>=4096) {pointer=null;toast('笔画已满，请先保存');return;}
    const pts=strokes.at(-1).points;
    if (pts.length && Math.hypot(x-pts.at(-1)[0],y-pts.at(-1)[1])<.001) return;
    pts.push([x,y]);
    draft.dirty=true;
    paint(ink,strokes);
  }
  ink.onpointerdown=e=>{
    if (!e.isPrimary || busy || !draft || e.button!==0) return;
    if (strokes.length>=64) return toast('最多绘制 64 条线');
    ink.setPointerCapture(e.pointerId);
    pointer=e.pointerId;
    strokes.push({color,points:[]});
    draw(e);
    if (!strokes.at(-1).points.length) strokes.pop();
  };
  ink.onpointermove=draw;
  ink.onlostpointercapture=()=>{pointer=null;};
  function exportNotes() {
    if (!markers.length) return toast('还没有可导出的标记');
    download(new Blob([JSON.stringify({title:name,asset_id:id,fps,markers},null,2)],{type:'application/json'}),name+'-标记.json');
  }
  function hotkey(e) {
    if (e.isComposing || e.defaultPrevented || e.ctrlKey || e.metaKey || e.altKey) return;
    if (e.key==='Escape' && draft) { leaveEdit();return; }
    if (e.target.closest('input, textarea, select, audio, [contenteditable="true"]')) return;
    if (e.key===' ' && e.target.closest('button') && e.target.matches(':focus-visible')) return;
    const act={' ':toggle,ArrowLeft:()=>jump(video.currentTime-5),ArrowRight:()=>jump(video.currentTime+5),
      ',':()=>step(-1),'.':()=>step(1),m:()=>mark(),s:screenshot}[e.key.toLowerCase()];
    if (act) {e.preventDefault();act();}
  }

  function renderSegments() {
    if (!chapters.length) {
      const spacing=length()/8;
      for(let i=0;i<8;i++) chapters.push({start:i*spacing,title:'片段 '+two(i+1)});
    }
    segmentList.replaceChildren(...chapters.map((ch,i)=>{
      const until=chapters[i+1]?.start ?? length();
      const at=ch.start+Math.min((until-ch.start)*.45,1.45);
      return h('button',{onclick:()=>jump(ch.start),title:ch.title},
        h('img',{loading:'lazy',src:imageAt(at),alt:''}),
        h('span',{},h('strong',{},ch.title),h('time',{},clock(ch.start))));
    }));
  }
  const fileChoice=h('select',{'aria-label':'切换视频',class:'rv-picker',onchange:e=>{
    if (!leaveEdit()){e.target.value=id;return;}
    location.hash='#/review/'+e.target.value;
  }},files.map(a=>h('option',{value:a.id,selected:a.id===id},a.label||a.id)));
  const nav=h('header',{class:'rv-head'},
    episode ? h('a',{href:episode.back,class:'rv-back'},'‹ 原作漫画') : h('a',{href:'#/library',class:'rv-back'},'‹ 素材库'),
    episode ? h('strong',{class:'rv-name'},name) : fileChoice, h('span',{class:'rv-spec'},asset.width?asset.width+' × '+asset.height+'　':'',+fps.toFixed(2)+' fps'),
    h('div',{class:'rv-spacer'}),
    h('a',{href:asset.url,download:name+'.mp4',class:'rv-btn'},'下载视频'),button('导出标记',exportNotes),episode?.account);
  root.append(nav,h('div',{class:'rv-desk'},
    h('aside',{class:'rv-scenes'}, h('div',{class:'rv-section'},'章节',h('span',{},clock(length()))),segmentList),
    stageBox, right));
  root.mounted=()=>{
    observer.observe(display);
    renderSegments();
    currentChapter=-1;
    renderList();
    drawTimeline();
    update();
    window.addEventListener('keydown',hotkey,{signal:controller.signal});
    window.addEventListener('beforeunload',e=>{if(draft?.dirty || draft?.recording?.isBusy()){e.preventDefault();e.returnValue='';}},{signal:controller.signal});
    document.title=name+' · 视频审片';
  };
  root.dispose=()=>{
    draft?.recording?.dispose();
    observer.disconnect();
    controller.abort();
    cancelAnimationFrame(raf);
    video.onerror=null;
    video.pause();
    video.removeAttribute('src');
    video.load();
  };
  return root;
}
