// Edit a local take. Only the parent marker's save action uploads it.
const RATE = 48000, LIMIT = 60;

async function wav(buffer) {
  if (buffer.duration < 0.15) throw Error('录音太短，请再录一次');
  if (buffer.duration > LIMIT + .001) throw Error('请使用 60 秒以内的音频');
  const frames = Math.min(Math.round(buffer.duration * RATE), LIMIT * RATE);
  const mix = new OfflineAudioContext(1, frames, RATE);
  const input = mix.createBufferSource();
  input.buffer = buffer;
  input.connect(mix.destination);
  input.start();
  const samples = (await mix.startRendering()).getChannelData(0);
  const bytes = new ArrayBuffer(44 + frames * 2);
  const header = new DataView(bytes);
  const tag = (at, text) => Array.from(text).forEach((v,i) => header.setUint8(at+i, v.charCodeAt(0)));
  tag(0,'RIFF'); header.setUint32(4, bytes.byteLength-8, true);
  tag(8,'WAVEfmt '); header.setUint32(16,16,true);
  header.setUint16(20,1,true); header.setUint16(22,1,true);
  header.setUint32(24,RATE,true); header.setUint32(28,RATE*2,true);
  header.setUint16(32,2,true); header.setUint16(34,16,true);
  tag(36,'data'); header.setUint32(40,frames*2,true);
  let peak = 0;
  for (let i=0; i<frames; i++) {
    const value = Math.max(-1, Math.min(1, samples[i]));
    peak = Math.max(peak, Math.abs(value));
    header.setInt16(44+i*2, Math.round(value * (value<0 ? 32768 : 32767)), true);
  }
  if (peak < 0.0001) throw Error('没有录到声音，请检查麦克风再试');
  return new Blob([bytes], {type:'audio/wav'});
}

function encode(blob) {
  return new Promise((resolve,reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result.split(',')[1]);
    reader.onerror = () => reject(Error('无法读取录音，请重试'));
    reader.readAsDataURL(blob);
  });
}

export function recordingEditor({h, marker, path, stamp, cue, onChange, onLock}) {
  const panel = h('section',{class:'rv-recording','aria-label':'标记录音'});
  const record = h('button',{type:'button',class:'rv-btn rv-rec-button',onclick:toggle});
  const file = h('input',{type:'file',accept:'audio/*',hidden:true,onchange:() => {
    const selected = file.files[0];
    file.value = '';
    if (selected) importFile(selected);
  }});
  const choose = h('button',{type:'button',class:'rv-rec-link',onclick:()=>file.click()},'选择音频');
  const timer = h('time',{},'');
  const hint = h('div',{class:'rv-rec-hint',role:'status'});
  const player = h('audio',{controls:true,preload:'metadata','aria-label':'试听录音'});
  const link = h('a',{class:'rv-rec-link',download:'录音-'+stamp.replaceAll(':','-')+'.wav'},'下载录音');
  const remove = h('button',{type:'button',class:'rv-rec-link rv-rec-remove',onclick:clear},'移除录音');
  const preview = h('div',{class:'rv-rec-preview'},player,
    h('div',{class:'rv-rec-row'},link,h('span',{class:'rv-spacer'}),remove));
  const meter = h('meter',{min:0,max:1,value:0,'aria-label':'麦克风音量'});
  panel.append(h('div',{class:'rv-rec-row'},record,meter,timer,h('span',{class:'rv-spacer'}),choose,file),
    preview,hint);
  if (cue) panel.prepend(h('div',{class:'rv-rec-cue'},h('small',{},'当前台词'),cue.zh || cue.ja));
  const saved = marker?.recording ? path + '/markers/' + marker.id + '/recording.wav' : '';
  let current = saved, pending, live, closed = false, state = 'idle', locked = false;
  function refresh() {
    if (closed) return;
    const running = state==='recording';
    record.textContent = {asking:'取消等待',recording:'停止录音',finishing:'正在处理…',
      idle:current ? '重新录音':'开始录音'}[state];
    panel.classList.toggle('is-recording',running);
    meter.hidden = !running;
    timer.hidden = !running;
    preview.hidden = state!=='idle' || !current;
    choose.hidden = state!=='idle';
    record.disabled = state==='finishing' || locked;
    choose.disabled = remove.disabled = locked;
    onLock(state!=='idle');
  }
  function show(url) {
    player.pause();
    if (current.startsWith('blob:')) URL.revokeObjectURL(current);
    current = url;
    if (url) {
      player.src = url;
      link.href = url;
    } else {
      player.removeAttribute('src');
      link.removeAttribute('href');
    }
    player.load();
  }
  function clear() {
    if (locked || state!=='idle') return;
    pending = saved ? null : undefined;
    show('');
    hint.textContent = saved ? '保存标记后将移除原录音' : '录音已移除';
    onChange();
    refresh();
  }
  function release() {
    const session = live;
    live = null;
    if (!session) return;
    clearTimeout(session.timeout);
    if (session.node) {
      session.node.port.onmessage = null;
      session.node.port.close();
      session.node.disconnect();
    }
    session.stream?.getTracks().forEach(track => track.stop());
    session.ctx.close().catch(()=>{});
  }
  function reset(message) {
    release();
    state='idle';
    hint.textContent=message;
    refresh();
  }
  async function accept(buffer) {
    const blob = await wav(buffer);
    if (closed) return;
    pending=blob;
    show(URL.createObjectURL(blob));
    onChange();
    reset('已录好 '+buffer.duration.toFixed(1)+' 秒，保存标记后生效');
  }
  async function importFile(selected) {
    if (state!=='idle' || locked || closed) return;
    if (selected.size>16*1024*1024) {
      hint.textContent='请选择不超过 16 MiB 的短音频';
      return;
    }
    state='finishing';
    player.pause();
    refresh();
    try {
      const decoder = new OfflineAudioContext(1,1,RATE);
      await accept(await decoder.decodeAudioData(await selected.arrayBuffer()));
    } catch (error) {
      reset(error.name==='Error' ? error.message : '音频无法打开，请尝试 WAV 或 MP3');
    }
  }
  async function toggle() {
    if (closed || locked || state==='finishing') return;
    if (state==='asking') return reset('已取消录音');
    if (state==='recording') return stop();
    if (!navigator.mediaDevices?.getUserMedia || !window.AudioWorkletNode || !window.AudioContext) {
      hint.textContent='请用支持麦克风的浏览器打开 HTTPS 页面，或选择音频文件';
      return;
    }
    let session;
    try {
      player.pause();
      state='asking';
      hint.textContent='请允许使用麦克风';
      refresh();
      const ctx = new AudioContext();
      session=live={ctx,chunks:[],count:0};
      await Promise.all([ctx.resume(),ctx.audioWorklet.addModule(new URL('./record-pcm.js',import.meta.url)),
        navigator.mediaDevices.getUserMedia({audio:{channelCount:1},video:false}).then(stream=>{
          if (session!==live) stream.getTracks().forEach(t=>t.stop());
          else session.stream=stream;
        })]);
      if (session!==live) return;
      if (document.hidden || !session.stream.active) return reset('已取消录音');
      const node=session.node=new AudioWorkletNode(ctx,'review-pcm',{
        numberOfOutputs:0,channelCount:1,channelCountMode:'explicit'
      });
      const failed=()=>{ if (live===session) reset('录音中断，请检查麦克风后重试'); };
      node.onprocessorerror=failed;
      session.stream.getAudioTracks()[0].onended=()=>{ if (session===live) stop(); };
      node.port.onmessage=({data})=>{
        if (session!==live) return;
        if (data===null) {
          release();
          state='finishing';
          refresh();
          if (!session.count) return reset('没有录到声音，请再试一次');
          const buffer=new AudioBuffer({numberOfChannels:1,length:session.count,sampleRate:ctx.sampleRate});
          let i=0;
          for (const chunk of session.chunks) { buffer.copyToChannel(chunk,0,i); i+=chunk.length; }
          accept(buffer).catch(error=>reset(error.message));
          return;
        }
        session.count+=data.length;
        session.chunks.push(data);
        let peak=0;
        for (const v of data) peak=Math.max(peak,Math.abs(v));
        meter.value=Math.min(1,Math.sqrt(peak)*1.5);
        timer.textContent=(session.count/ctx.sampleRate).toFixed(1)+' s';
      };
      state='recording';
      timer.textContent='0.0 s';
      meter.value=0;
      hint.textContent='正在录音，最长 60 秒';
      refresh();
      session.source=ctx.createMediaStreamSource(session.stream);
      session.source.connect(node);
      session.timeout=setTimeout(stop,LIMIT*1000);
    } catch(error) {
      if (closed || (session && session!==live)) return;
      const messages={NotAllowedError:'未获麦克风权限，请在浏览器中允许或选择音频文件',
        NotFoundError:'未找到麦克风，请连接麦克风或选择音频文件',
        NotReadableError:'麦克风不可用，请检查设备是否被占用'};
      reset(messages[error.name] || '无法启动录音，请检查设备或选择音频文件');
    }
  }
  function stop() {
    if (state!=='recording' || !live) return;
    state='finishing';
    refresh();
    clearTimeout(live.timeout);
    live.timeout=setTimeout(()=>reset('录音中断，请重试'),2000);
    live.node.port.postMessage('stop');
    live.stream.getTracks().forEach(t=>t.stop());
  }
  const hidden=event=>{
    if (event.type==='visibilitychange' && !document.hidden) return;
    player.pause();
    if (state==='asking') reset('已取消录音');
    else stop();
  };
  const paste=e=>{
    const item=Array.from(e.clipboardData?.files || []).find(f=>f.type.startsWith('audio/'));
    if (item && state==='idle' && !locked) {
      e.preventDefault();
      importFile(item);
    }
  };
  document.addEventListener('visibilitychange',hidden);
  document.addEventListener('paste',paste);
  window.addEventListener('pagehide',hidden);
  if (saved) show(saved);
  else hint.textContent='最长 60 秒，保存标记后上传';
  refresh();
  return {
    panel,
    isBusy:()=>state!=='idle',
    setLocked(value) { locked=value; refresh(); },
    value:()=>pending instanceof Blob ? encode(pending) : pending,
    dispose() {
      closed=true;
      release();
      show('');
      document.removeEventListener('visibilitychange',hidden);
      document.removeEventListener('paste',paste);
      window.removeEventListener('pagehide',hidden);
    }
  };
}
