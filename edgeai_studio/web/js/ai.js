/** EdgeAI Studio — AI 预标：模型列表与推理进度（非阻塞 + 过程感知） */
let _aiInferBusy = false;
let _aiInferMode = 'current';
let _aiDockHideTimer = null;
let _aiPulseTimer = null;
let _aiPhaseStartedAt = 0;
let _aiLastProgressAt = 0;
let _aiLastMessage = '';
let _aiLastPhase = '';
let _aiIndeterminate = false;
let _aiTipIndex = 0;

const _AI_LOAD_TIPS = [
  '正在加载检测模型，请稍候…',
  '首次使用可能下载权重，请保持网络畅通',
  '正在初始化 ONNX 推理引擎…',
  '模型越大加载越慢，状态条跳动表示仍在工作',
  '可关闭弹窗继续翻页标注，不影响后台加载',
];

function onAIModelsListed(info) {
  const sel = document.getElementById('aiModelSelect');
  const st = document.getElementById('aiInferStatus');
  if (!sel) return;
  const models = (info && info.models) || [];
  if (!info || !info.ok || !models.length) {
    sel.innerHTML = `<option value="">${(info && info.message) || '暂无可用检测模型'}</option>`;
    if (st) st.textContent = (info && info.message) || '模型列表为空';
    return;
  }
  const prev = sel.value;
  sel.innerHTML = models.map(m =>
    `<option value="${String(m.config_file).replace(/"/g, '&quot;')}">${m.display_name}${m.custom ? '（自定义）' : ''}</option>`
  ).join('');
  if (prev && [...sel.options].some(o => o.value === prev)) sel.value = prev;
  if (st) st.textContent = info.message || `已加载 ${models.length} 个模型`;
}

function getAIInferPayload() {
  const sel = document.getElementById('aiModelSelect');
  const conf = Number(document.getElementById('confSlider')?.value || 0.5);
  const replace = !!document.getElementById('aiReplaceToggle')?.checked;
  let paths = [];
  if (_aiInferMode === 'batch') {
    paths = frames.filter(f => f && f.path && !(f.boxes && f.boxes.length)).map(f => f.path);
  } else {
    const f = frames[currentIndex];
    if (f && f.path) paths = [f.path];
  }
  return {
    config_file: sel?.value || '',
    conf,
    replace: _aiInferMode === 'batch' ? true : replace,
    mode: _aiInferMode,
    paths
  };
}

function _clearAIDockHideTimer() {
  if (_aiDockHideTimer) {
    clearTimeout(_aiDockHideTimer);
    _aiDockHideTimer = null;
  }
}

function _fmtAIWait(sec) {
  const s = Math.max(0, Math.round(Number(sec) || 0));
  const mm = String(Math.floor(s / 60)).padStart(2, '0');
  const ss = String(s % 60).padStart(2, '0');
  return `${mm}m ${ss}s`;
}

function _setAIIndeterminate(on) {
  _aiIndeterminate = !!on;
  ['aiProgressBar', 'aiDockBar'].forEach((id) => {
    const el = document.getElementById(id);
    if (!el) return;
    el.classList.toggle('ai-progress-indeterminate', !!on);
    if (on && (!el.style.width || el.style.width === '0%')) el.style.width = '42%';
  });
  if (on) {
    StudioUI.setProgress(_aiProgressRefs, { show: true, pctText: '…' });
    const dockPct = document.getElementById('aiDockPct');
    if (dockPct) dockPct.textContent = '…';
  }
}

function _setAIToolbarBusy(busy) {
  const pulse = document.getElementById('aiToolbarPulse');
  const btn = document.getElementById('aiToolbarBtn');
  if (pulse) pulse.classList.toggle('hidden', !busy);
  if (btn) {
    btn.classList.toggle('bg-purple-600/25', !!busy);
    btn.classList.toggle('border', !!busy);
    btn.classList.toggle('border-purple-500/50', !!busy);
    btn.title = busy ? 'AI 预标进行中（点开查看设置）' : 'AI 预标注 (M)';
  }
}

function _showAIStatusDock(show) {
  const dock = document.getElementById('aiStatusDock');
  if (!dock) return;
  dock.classList.toggle('hidden', !show);
}

function _clearAIPulse() {
  if (_aiPulseTimer) {
    clearInterval(_aiPulseTimer);
    _aiPulseTimer = null;
  }
}

function _armAIPulse() {
  _clearAIPulse();
  _aiPhaseStartedAt = Date.now();
  _aiLastProgressAt = Date.now();
  _aiTipIndex = 0;
  _aiPulseTimer = setInterval(_tickAIPulse, 1000);
  _tickAIPulse();
}

function _tickAIPulse() {
  if (!_aiInferBusy) {
    _clearAIPulse();
    return;
  }
  const sec = Math.max(0, Math.round((Date.now() - _aiPhaseStartedAt) / 1000));
  const silent = Date.now() - _aiLastProgressAt;
  const elapsedEl = document.getElementById('aiDockElapsed');
  const hintEl = document.getElementById('aiDockHint');
  const modalHint = document.getElementById('aiProgressHint');
  const labelEl = document.getElementById('aiProgressLabel');
  const waitTxt = _fmtAIWait(sec);
  if (elapsedEl) elapsedEl.textContent = `已等待 ${waitTxt}`;

  const loadingLike = /load|download|status|start|排队|提交|加载|下载/i.test(_aiLastPhase || '');
  if (loadingLike || _aiIndeterminate || silent > 2500) {
    _setAIIndeterminate(true);
    const tip = _AI_LOAD_TIPS[_aiTipIndex % _AI_LOAD_TIPS.length];
    _aiTipIndex += 1;
    if (hintEl) {
      hintEl.textContent = silent > 8000
        ? `${tip}（超过 8 秒无新进度属正常，大模型首次加载更久）`
        : tip;
    }
    if (modalHint) {
      modalHint.textContent = silent > 8000
        ? `${tip} · 已等待 ${waitTxt}（属正常，请稍候）`
        : `${tip} · 已等待 ${waitTxt}`;
      modalHint.className = 'text-[10px] text-purple-300/90 leading-relaxed animate-pulse';
    }
    if (labelEl) labelEl.textContent = `加载模型 · ${waitTxt}`;
    // 前端兜底：后端心跳未到时，也不让状态停在一句「加载模型」+ 0%
    const detail = _aiLastMessage
      ? `${_aiLastMessage.replace(/\s*·\s*已等待.*/, '')} · 已等待 ${waitTxt}`
      : `加载中 · 已等待 ${waitTxt} · ${tip}`;
    const detailEl = document.getElementById('aiDockDetail');
    const st = document.getElementById('aiInferStatus');
    if (detailEl) detailEl.textContent = detail;
    if (st) {
      st.className = 'text-[11px] text-purple-300 min-h-[1.25rem] leading-relaxed';
      st.textContent = detail;
    }
  } else if (elapsedEl) {
    elapsedEl.textContent = `可继续标注 · ${waitTxt}`;
    if (modalHint) modalHint.className = 'text-[10px] text-slate-500 leading-relaxed';
  }
}

function _paintAIStatusDock({
  title,
  detail,
  percent,
  phase,
  tone = 'busy',
  indeterminate,
} = {}) {
  _showAIStatusDock(true);
  const titleEl = document.getElementById('aiDockTitle');
  const detailEl = document.getElementById('aiDockDetail');
  const phaseEl = document.getElementById('aiDockPhase');
  const bar = document.getElementById('aiDockBar');
  const pctEl = document.getElementById('aiDockPct');
  const dot = document.getElementById('aiDockDot');
  if (titleEl && title != null) titleEl.textContent = title;
  if (detailEl && detail != null) detailEl.textContent = detail;
  if (phaseEl && phase != null) phaseEl.textContent = phase;
  if (indeterminate != null) _setAIIndeterminate(indeterminate);
  if (!_aiIndeterminate && percent != null && Number.isFinite(Number(percent))) {
    const p = Math.max(0, Math.min(100, Math.round(Number(percent))));
    if (bar) bar.style.width = `${p}%`;
    if (pctEl) pctEl.textContent = `${p}%`;
  }
  if (dot) {
    const busy = tone === 'busy';
    dot.className = busy
      ? 'mt-1 w-2.5 h-2.5 rounded-full bg-purple-400 animate-pulse shrink-0 ring-4 ring-purple-400/20'
      : tone === 'ok'
        ? 'mt-1 w-2.5 h-2.5 rounded-full bg-emerald-400 shrink-0 ring-4 ring-emerald-400/20'
        : tone === 'empty'
          ? 'mt-1 w-2.5 h-2.5 rounded-full bg-amber-400 shrink-0 ring-4 ring-amber-400/20'
          : 'mt-1 w-2.5 h-2.5 rounded-full bg-rose-400 shrink-0 ring-4 ring-rose-400/20';
  }
}

function _setAIBusy(busy) {
  _aiInferBusy = !!busy;
  StudioUI.setBusy('aiRunBtn', busy, { cursor: false });
  _setAIToolbarBusy(busy);
  if (busy) {
    _clearAIDockHideTimer();
    _armAIPulse();
    _paintAIStatusDock({
      title: _aiInferMode === 'batch' ? '批量 AI 预标进行中' : 'AI 预标进行中',
      detail: '已提交，正在连接后台…',
      percent: 4,
      phase: '排队',
      tone: 'busy',
      indeterminate: true,
    });
  } else {
    _clearAIPulse();
    _setAIIndeterminate(false);
  }
}

function _beginAIInfer(mode, statusText) {
  _aiInferMode = mode;
  _aiLastMessage = statusText || '正在提交推理…';
  _aiLastPhase = '提交';
  _setAIBusy(true);
  // 弹窗保留：用户能立刻看到跳动进度；可自行关闭，右下角 dock 继续感知
  showToast(mode === 'batch'
    ? '批量预标已开始 · 进度条跳动表示仍在工作，可关窗继续标注'
    : '预标已开始 · 进度条跳动表示仍在工作，可关窗继续标注');
  const st = document.getElementById('aiInferStatus');
  if (st) {
    st.className = 'text-[11px] text-purple-300 min-h-[1.25rem] leading-relaxed';
    st.textContent = statusText || '正在提交推理…';
  }
  const runBtn = document.getElementById('aiRunBtn');
  if (runBtn) runBtn.textContent = '加载 / 推理中…';
  _paintAIStatusDock({
    title: mode === 'batch' ? '批量 AI 预标进行中' : 'AI 预标进行中',
    detail: statusText || '正在提交推理…',
    percent: 6,
    phase: '提交',
    tone: 'busy',
    indeterminate: true,
  });
  StudioUI.setProgress(_aiProgressRefs, {
    show: true,
    label: '正在启动…',
    pctText: '…',
  });
  _setAIIndeterminate(true);
  const modalHint = document.getElementById('aiProgressHint');
  if (modalHint) {
    modalHint.className = 'text-[10px] text-purple-300/90 leading-relaxed animate-pulse';
    modalHint.textContent = '进度条滑动 = 仍在工作；首次加载可能下载权重，请稍候';
  }
  studioBridge('studio://ai-run');
}

function runAIOnCurrentFrame() {
  if (_aiInferBusy) { showToast('正在推理，请稍候…右下角可看进度'); return; }
  if (!frames.length) { showToast('请先导入图像'); return; }
  const f = frames[currentIndex];
  if (!f || !f.path) { showToast('当前帧无本地路径，请用壳导入图像'); return; }
  const sel = document.getElementById('aiModelSelect');
  if (!sel || !sel.value) { showToast('请先选择模型'); return; }
  const name = f.shortName || f.fullName || '当前帧';
  _beginAIInfer('current', `正在预标：${name}`);
}

function runBatchAIPrelabel() {
  if (_aiInferBusy) { showToast('正在推理，请稍候…右下角可看进度'); return; }
  if (!frames.length) { showToast('请先导入图像'); return; }
  const empty = frames.filter(f => f && f.path && !(f.boxes && f.boxes.length));
  if (!empty.length) { showToast('没有空样本可预标（已有框的图已跳过）'); return; }
  const sel = document.getElementById('aiModelSelect');
  if (!sel || !sel.value) {
    openAIModal();
    showToast('请先在弹窗中选择模型，再点「批量空样本」');
    return;
  }
  _beginAIInfer('batch', `批量推理 ${empty.length} 张空样本…`);
}

function _showAIProgress(show) {
  StudioUI.setProgress(_aiProgressRefs, { show: !!show });
}

function _setAIProgress(pct, label, { indeterminate = false } = {}) {
  if (indeterminate) {
    StudioUI.setProgress(_aiProgressRefs, {
      show: true,
      label: label || undefined,
      pctText: '…',
    });
    _setAIIndeterminate(true);
    return;
  }
  _setAIIndeterminate(false);
  const p = Math.max(0, Math.min(100, Math.round(Number(pct) || 0)));
  StudioUI.setProgress(_aiProgressRefs, {
    show: true,
    percent: p,
    pctText: `${p}%`,
    label: label || undefined,
  });
}

function _syncAIStatusMessage(message, { pct, label, phase, indeterminate } = {}) {
  _aiLastProgressAt = Date.now();
  if (message) _aiLastMessage = message;
  if (phase) _aiLastPhase = phase;
  const st = document.getElementById('aiInferStatus');
  if (st && message) {
    st.className = 'text-[11px] text-purple-300 min-h-[1.25rem] leading-relaxed';
    st.textContent = message;
  }
  const indet = indeterminate === true || pct == null || Number(pct) <= 0 && /load|download/i.test(phase || '');
  if (pct != null || label) _setAIProgress(pct != null ? pct : 0, label, { indeterminate: indet });
  else if (indet) _setAIIndeterminate(true);
  _paintAIStatusDock({
    title: _aiInferMode === 'batch' ? '批量 AI 预标进行中' : 'AI 预标进行中',
    detail: message || label || '处理中…',
    percent: indet ? undefined : pct,
    phase: phase || label || '进行中',
    tone: 'busy',
    indeterminate: indet,
  });
}

function onAIInferProgress(info) {
  if (!info) return;
  if (!_aiInferBusy) _setAIBusy(true);
  else {
    _aiInferBusy = true;
    _setAIToolbarBusy(true);
  }
  _aiLastProgressAt = Date.now();
  const phase = info.phase || info.status || '';
  const indet = info.indeterminate === true
    || phase === 'load' || phase === 'loading'
    || phase === 'download' || info.heartbeat;
  if (phase === 'download' || info.status === 'download') {
    _syncAIStatusMessage(info.message || '正在下载模型权重…', {
      pct: info.pct,
      label: '下载模型权重',
      phase: '下载',
      indeterminate: info.pct == null || Number(info.pct) <= 0,
    });
    return;
  }
  if (phase === 'load' || phase === 'loading' || info.status === 'loading') {
    const wait = info.elapsed_sec != null ? ` · ${info.elapsed_sec}s` : '';
    _syncAIStatusMessage(info.message || '正在加载模型…', {
      pct: info.pct,
      label: `加载模型${wait}`,
      phase: '加载',
      indeterminate: true,
    });
    return;
  }
  if (phase === 'load_done') {
    _syncAIStatusMessage(info.message || '模型已就绪，开始推理…', {
      pct: 100,
      label: '模型已就绪',
      phase: '就绪',
      indeterminate: false,
    });
    return;
  }
  if (phase === 'infer' || info.status === 'progress') {
    let pct = info.pct;
    if (pct == null && info.total) pct = Math.round(((info.current || 0) / info.total) * 100);
    const cur = info.current || 0;
    const total = info.total || 0;
    _syncAIStatusMessage(info.message || `推理 ${cur}/${total}`, {
      pct: pct || 0,
      label: `推理 ${cur}/${total}`,
      phase: total ? `${cur}/${total}` : '推理',
      indeterminate: false,
    });
    return;
  }
  if (info.status === 'start') {
    _syncAIStatusMessage(info.message || '开始 AI 预标…', {
      pct: 4,
      label: '准备中',
      phase: '开始',
      indeterminate: true,
    });
    return;
  }
  if (info.status === 'status' || info.message) {
    _syncAIStatusMessage(info.message || '', {
      phase: _aiLastPhase || '状态',
      indeterminate: _aiIndeterminate,
    });
  }
}

function onAIInferResult(info) {
  _setAIBusy(false);
  _clearAIDockHideTimer();
  _clearAIPulse();
  _setAIIndeterminate(false);
  const runBtn = document.getElementById('aiRunBtn');
  if (runBtn) runBtn.textContent = '对当前帧预标';
  const modalHint = document.getElementById('aiProgressHint');
  if (modalHint) modalHint.className = 'text-[10px] text-slate-500 leading-relaxed';
  const st = document.getElementById('aiInferStatus');
  if (!info || !info.ok) {
    const msg = (info && info.message) || 'AI 预标失败';
    if (st) { st.textContent = msg; st.className = 'text-[11px] text-rose-400 min-h-[1.25rem] leading-relaxed'; }
    _setAIProgress(0, '失败');
    _paintAIStatusDock({
      title: 'AI 预标失败',
      detail: msg,
      percent: 0,
      phase: '失败',
      tone: 'error',
      indeterminate: false,
    });
    const hint = document.getElementById('aiDockHint');
    if (hint) hint.textContent = '可打开设置重试，或检查网络 / onnxruntime';
    showToast(msg);
    _aiDockHideTimer = setTimeout(() => _showAIStatusDock(false), 8000);
    return;
  }
  const level = info.level || ((info.total_boxes || 0) > 0 ? 'ok' : 'empty');
  const byPath = new Map();
  (info.frames || []).forEach(r => { if (r && r.path) byPath.set(r.path, r); });
  const replace = info.replace !== false;
  let applied = 0;
  let boxCount = 0;
  const labelNames = [...(info.labels || [])];
  frames.forEach(f => {
    if (!f || !f.path || !byPath.has(f.path)) return;
    const r = byPath.get(f.path);
    if (r.error) return;
    const boxes = Array.isArray(r.boxes) ? r.boxes : [];
    if (f.path === frames[currentIndex]?.path) pushHistory();
    if (replace) f.boxes = boxes;
    else f.boxes = (f.boxes || []).concat(boxes);
    boxes.forEach(b => { if (b && b.label) labelNames.push(b.label); });
    boxCount += boxes.length;
    applied += 1;
  });
  mergeImportedLabels(labelNames, true);
  if (frames[currentIndex]?.boxes?.length) {
    selectedBoxId = frames[currentIndex].boxes[frames[currentIndex].boxes.length - 1].id;
  }
  renderAll();
  renderDatasetGrid();
  const msg = info.message || (boxCount
    ? `AI 预标完成：${applied} 张，${boxCount} 框`
    : '未检测到目标');
  if (st) {
    st.textContent = msg;
    st.className = level === 'ok'
      ? 'text-[11px] text-emerald-400 min-h-[1.25rem] leading-relaxed'
      : level === 'empty'
        ? 'text-[11px] text-amber-300 min-h-[1.25rem] leading-relaxed'
        : 'text-[11px] text-rose-400 min-h-[1.25rem] leading-relaxed';
  }
  _setAIProgress(100, level === 'ok' ? '完成' : (level === 'empty' ? '未检出' : '失败'));
  _paintAIStatusDock({
    title: level === 'ok' ? 'AI 预标完成' : (level === 'empty' ? '未检出目标' : 'AI 预标结束'),
    detail: msg,
    percent: 100,
    phase: level === 'ok' ? '完成' : (level === 'empty' ? '空结果' : '结束'),
    tone: level === 'ok' ? 'ok' : (level === 'empty' ? 'empty' : 'error'),
    indeterminate: false,
  });
  const hint = document.getElementById('aiDockHint');
  if (hint) {
    hint.textContent = level === 'ok'
      ? '框已画在画布上，请人工确认后点「合格」'
      : '可调低置信度或换模型后重试';
  }
  showToast(msg);
  _aiDockHideTimer = setTimeout(() => _showAIStatusDock(false), level === 'ok' ? 5000 : 8000);
}

function frameHasAnnotation(f) {
  if (!f) return false;
  if (Array.isArray(f.boxes) && f.boxes.length) return true;
  if (String(f.note || '').trim()) return true;
  if (String(f.vlmText || '').trim()) return true;
  return false;
}

function framesForScope(scope) {
  const s = scope || 'labeled';
  let list = frames.filter(f => f && f.path);
  if (s === 'current') {
    const f = frames[currentIndex];
    list = f && f.path ? [f] : [];
  } else if (s === 'pass') {
    list = list.filter(f => f.status === 'pass');
  } else if (s === 'labeled') {
    list = list.filter(frameHasAnnotation);
  }
  return list;
}
