/** EdgeAI Studio — AI 预标：模型列表与推理进度 */
let _aiInferBusy = false;
let _aiInferMode = 'current';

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

function _setAIBusy(busy) {
  _aiInferBusy = !!busy;
  StudioUI.setBusy('aiRunBtn', busy, { cursor: false });
}

function runAIOnCurrentFrame() {
  if (_aiInferBusy) { showToast('正在推理，请稍候…'); return; }
  if (!frames.length) { showToast('请先导入图像'); return; }
  const f = frames[currentIndex];
  if (!f || !f.path) { showToast('当前帧无本地路径，请用壳导入图像'); return; }
  const sel = document.getElementById('aiModelSelect');
  if (!sel || !sel.value) { showToast('请先选择模型'); return; }
  _aiInferMode = 'current';
  _setAIBusy(true);
  const st = document.getElementById('aiInferStatus');
  if (st) st.textContent = '正在提交推理…';
  studioBridge('studio://ai-run');
}

function runBatchAIPrelabel() {
  if (_aiInferBusy) { showToast('正在推理，请稍候…'); return; }
  if (!frames.length) { showToast('请先导入图像'); return; }
  const empty = frames.filter(f => f && f.path && !(f.boxes && f.boxes.length));
  if (!empty.length) { showToast('没有空样本可预标（已有框的图已跳过）'); return; }
  const sel = document.getElementById('aiModelSelect');
  if (!sel || !sel.value) {
    openAIModal();
    showToast('请先在弹窗中选择模型，再点「批量空样本」');
    return;
  }
  _aiInferMode = 'batch';
  _setAIBusy(true);
  openAIModal();
  const st = document.getElementById('aiInferStatus');
  if (st) st.textContent = `批量推理 ${empty.length} 张空样本…`;
  studioBridge('studio://ai-run');
}

function _showAIProgress(show) {
  StudioUI.setProgress(_aiProgressRefs, { show: !!show });
}

function _setAIProgress(pct, label) {
  StudioUI.setProgress(_aiProgressRefs, {
    show: true,
    percent: Math.max(0, Math.min(100, Math.round(Number(pct) || 0))),
    label: label || undefined
  });
}

function onAIInferProgress(info) {
  if (!info) return;
  const st = document.getElementById('aiInferStatus');
  const phase = info.phase || info.status || '';
  if (phase === 'download' || info.status === 'download') {
    _setAIProgress(info.pct, '下载模型权重');
    if (st) st.textContent = info.message || '正在下载…';
    return;
  }
  if (phase === 'load' || info.status === 'loading') {
    _setAIProgress(info.pct || 0, '加载模型');
    if (st) st.textContent = info.message || '正在加载模型…';
    return;
  }
  if (phase === 'load_done') {
    _setAIProgress(100, '模型已就绪');
    if (st) st.textContent = info.message || '';
    return;
  }
  if (phase === 'infer' || info.status === 'progress') {
    let pct = info.pct;
    if (pct == null && info.total) pct = Math.round(((info.current || 0) / info.total) * 100);
    _setAIProgress(pct || 0, `推理 ${info.current || 0}/${info.total || 0}`);
    if (st) st.textContent = info.message || '';
    return;
  }
  if (info.status === 'start') {
    _setAIProgress(0, '准备中');
    if (st) {
      st.className = 'text-[11px] text-slate-500 min-h-[1.25rem] leading-relaxed';
      st.textContent = info.message || '开始 AI 预标…';
    }
    return;
  }
  if (st && info.message) {
    st.className = 'text-[11px] text-slate-500 min-h-[1.25rem] leading-relaxed';
    st.textContent = info.message;
  }
}

function onAIInferResult(info) {
  _setAIBusy(false);
  const st = document.getElementById('aiInferStatus');
  if (!info || !info.ok) {
    const msg = (info && info.message) || 'AI 预标失败';
    if (st) { st.textContent = msg; st.className = 'text-[11px] text-rose-400 min-h-[1.25rem] leading-relaxed'; }
    _setAIProgress(0, '失败');
    showToast(msg);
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
    if (r.error) return; // keep existing boxes on hard failure for that frame
    const boxes = Array.isArray(r.boxes) ? r.boxes : [];
    if (f.path === frames[currentIndex]?.path) pushHistory();
    if (replace) f.boxes = boxes;
    else f.boxes = (f.boxes || []).concat(boxes);
    boxes.forEach(b => { if (b && b.label) labelNames.push(b.label); });
    boxCount += boxes.length;
    // 有框不自动合格：质检需人工点「合格 / 不合格」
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
  _setAIProgress(level === 'ok' ? 100 : (level === 'empty' ? 100 : 0), level === 'ok' ? '完成' : (level === 'empty' ? '未检出' : '失败'));
  showToast(msg);
  // Only auto-close when we actually got boxes
  if (level === 'ok' && boxCount > 0) closeModal('aiModal');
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
  // 'all' keeps every frame with a local path (may write empty JSON)
  return list;
}
