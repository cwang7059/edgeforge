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
let _aiDownloadPct = null; // 有真实下载进度时不为 null
let _aiModelsLoaded = false;
let _aiModelsLoading = false;
let _aiModelsSig = '';
let _aiModelItems = [];
let _aiModelFiltered = [];
let _aiModelActiveIdx = -1;
let _aiModelMenuOpen = false;
let _aiStreamedPaths = new Set();
let _aiLiveRenderTimer = null;
let _aiLiveDirtyThumbs = false;
let _aiLiveDirtyLabels = false;
let _aiLiveDirtyCanvas = false;

function _clearAILiveRender() {
  if (_aiLiveRenderTimer) {
    clearTimeout(_aiLiveRenderTimer);
    _aiLiveRenderTimer = null;
  }
  _aiLiveDirtyThumbs = false;
  _aiLiveDirtyLabels = false;
  _aiLiveDirtyCanvas = false;
}

function _flushAILiveRender() {
  _aiLiveRenderTimer = null;
  const doCanvas = _aiLiveDirtyCanvas;
  const doLabels = _aiLiveDirtyLabels;
  const doThumbs = _aiLiveDirtyThumbs;
  _aiLiveDirtyCanvas = false;
  _aiLiveDirtyLabels = false;
  _aiLiveDirtyThumbs = false;
  if (doCanvas) {
    if (typeof renderBoxes === 'function') renderBoxes();
    if (typeof renderObjectsList === 'function') renderObjectsList();
  }
  if (doLabels) {
    if (typeof renderLabelsList === 'function') renderLabelsList();
  }
  if (doThumbs) {
    if (typeof renderThumbs === 'function') renderThumbs();
  }
  if (doLabels || doThumbs) {
    if (typeof syncLabelBrowseBar === 'function') syncLabelBrowseBar();
  }
}

function _scheduleAILiveRender({ canvas = false, labelsDirty = false, thumbs = false } = {}) {
  if (canvas) _aiLiveDirtyCanvas = true;
  if (labelsDirty) _aiLiveDirtyLabels = true;
  if (thumbs) _aiLiveDirtyThumbs = true;
  if (canvas) {
    // 当前正在看的这一帧立刻刷新画布
    if (typeof renderBoxes === 'function') renderBoxes();
    if (typeof renderObjectsList === 'function') renderObjectsList();
    _aiLiveDirtyCanvas = false;
  }
  if (!_aiLiveRenderTimer && (_aiLiveDirtyLabels || _aiLiveDirtyThumbs)) {
    _aiLiveRenderTimer = setTimeout(_flushAILiveRender, 250);
  }
}

function _applyOneAIFrame(r, conflict) {
  if (!r || !r.path || r.error) return null;
  const target = frames.find((f) => f && f.path === r.path);
  if (!target) return null;
  const boxes = Array.isArray(r.boxes) ? r.boxes : [];
  if (target.path === frames[currentIndex]?.path) pushHistory();
  if (conflict === 'merge') {
    target.boxes = _mergeAiBoxes(target.boxes || [], boxes);
  } else if (conflict === 'append') {
    target.boxes = (target.boxes || []).concat(boxes);
  } else {
    target.boxes = boxes;
  }
  const hasBoxes = Array.isArray(target.boxes) && target.boxes.length > 0;
  const aiEmptyChanged = !!target.aiEmpty !== !hasBoxes;
  target.aiEmpty = !hasBoxes;
  const newLabels = [];
  (target.boxes || []).forEach((b) => { if (b && b.label) newLabels.push(b.label); });
  return {
    target,
    boxCount: boxes.length,
    isCurrent: target.path === frames[currentIndex]?.path,
    newLabels,
    aiEmptyChanged,
  };
}

function _setTextStable(el, text, { title } = {}) {
  if (!el || text == null) return;
  const next = String(text);
  if (el.textContent !== next) el.textContent = next;
  const tip = title != null ? String(title) : next;
  if (el.getAttribute('title') !== tip) el.setAttribute('title', tip);
}

function _fmtAIBytes(n) {
  const v = Number(n) || 0;
  if (v < 1024) return `${v} B`;
  if (v < 1024 * 1024) return `${(v / 1024).toFixed(1)} KB`;
  if (v < 1024 * 1024 * 1024) return `${(v / (1024 * 1024)).toFixed(1)} MB`;
  return `${(v / (1024 * 1024 * 1024)).toFixed(2)} GB`;
}

function _syncAIModelHubSelect(hub) {
  const hubSel = document.getElementById('aiModelHubSelect');
  if (!hubSel) return;
  const v = (hub === 'github' || hub === 'modelscope') ? hub : 'modelscope';
  if (hubSel.value !== v) hubSel.value = v;
}

function onAIModelsListed(info) {
  _aiModelsLoading = false;
  const sel = document.getElementById('aiModelSelect');
  const st = document.getElementById('aiInferStatus');
  if (!sel) return;
  if (info && info.model_hub) _syncAIModelHubSelect(info.model_hub);
  const models = (info && info.models) || [];
  if (!info || !info.ok || !models.length) {
    _aiModelsLoaded = false;
    _aiModelsSig = '';
    const emptyMsg = (info && info.message) || '暂无可用检测模型';
    sel.innerHTML = '';
    const opt = document.createElement('option');
    opt.value = '';
    opt.textContent = emptyMsg;
    sel.appendChild(opt);
    _aiModelItems = [];
    _syncAIModelTrigger(emptyMsg);
    _renderAIModelList();
    if (st) st.textContent = (info && info.message) || '模型列表为空';
    return;
  }
  const sig = models.map(m => `${m.config_file}|${m.display_name}|${m.custom ? 1 : 0}`).join('\n');
  if (_aiModelsLoaded && sig === _aiModelsSig) {
    if (st) st.textContent = info.message || `已加载 ${models.length} 个模型`;
    return;
  }
  const prev = sel.value;
  _aiModelItems = models.map(m => ({
    value: String(m.config_file || ''),
    label: `${m.display_name || m.config_file || ''}${m.custom ? '（自定义）' : ''}`,
    custom: !!m.custom,
  }));
  sel.innerHTML = '';
  _aiModelItems.forEach((item) => {
    const opt = document.createElement('option');
    opt.value = item.value;
    opt.textContent = item.label;
    sel.appendChild(opt);
  });
  if (prev && [...sel.options].some(o => o.value === prev)) sel.value = prev;
  _syncAIModelTrigger();
  _renderAIModelList();
  _aiModelsLoaded = true;
  _aiModelsSig = sig;
  if (st) st.textContent = info.message || `已加载 ${models.length} 个模型`;
}

function preloadAIModels() {
  if (location.protocol !== 'file:') return;
  if (_aiModelsLoaded || _aiModelsLoading) return;
  _aiModelsLoading = true;
  studioBridge('studio://ai-models');
}

function _syncAIModelTrigger(fallbackText) {
  const sel = document.getElementById('aiModelSelect');
  const labelEl = document.getElementById('aiModelLabel');
  if (!labelEl) return;
  const curVal = sel ? sel.value : '';
  const hit = _aiModelItems.find(item => item.value === curVal);
  if (hit) {
    labelEl.textContent = hit.label;
    labelEl.title = hit.label;
  } else if (fallbackText) {
    labelEl.textContent = fallbackText;
    labelEl.title = fallbackText;
  } else if (sel && sel.options.length && sel.selectedIndex >= 0) {
    const txt = sel.options[sel.selectedIndex].textContent || '';
    labelEl.textContent = txt;
    labelEl.title = txt;
  }
}

function _renderAIModelList(scrollToSelected = false) {
  const listEl = document.getElementById('aiModelList');
  const sel = document.getElementById('aiModelSelect');
  const searchEl = document.getElementById('aiModelSearch');
  if (!listEl) return;
  const q = (searchEl ? searchEl.value : '').trim().toLowerCase();
  const curVal = sel ? sel.value : '';
  _aiModelFiltered = q
    ? _aiModelItems.filter(item => item.label.toLowerCase().includes(q) || item.value.toLowerCase().includes(q))
    : _aiModelItems.slice();
  listEl.innerHTML = '';
  if (!_aiModelFiltered.length) {
    _aiModelActiveIdx = -1;
    const empty = document.createElement('div');
    empty.className = 'px-3 py-4 text-center text-[11px] text-slate-500';
    empty.textContent = _aiModelItems.length ? '未找到匹配的模型' : '暂无可用检测模型';
    listEl.appendChild(empty);
    return;
  }
  if (_aiModelActiveIdx < 0 || _aiModelActiveIdx >= _aiModelFiltered.length) {
    const selIdx = _aiModelFiltered.findIndex(item => item.value === curVal);
    _aiModelActiveIdx = selIdx >= 0 ? selIdx : 0;
  }
  let selectedNode = null;
  _aiModelFiltered.forEach((item, idx) => {
    const isSel = item.value === curVal;
    const isAct = idx === _aiModelActiveIdx;
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.setAttribute('role', 'option');
    btn.setAttribute('aria-selected', isSel ? 'true' : 'false');
    btn.dataset.idx = String(idx);
    btn.className = 'ai-model-item' + (isSel ? ' is-selected' : '') + (isAct ? ' is-active' : '');

    const nameSpan = document.createElement('span');
    nameSpan.className = 'truncate min-w-0 flex-1';
    nameSpan.textContent = item.label;
    btn.appendChild(nameSpan);

    if (isSel) {
      const check = document.createElement('span');
      check.className = 'ai-model-check';
      check.textContent = '✓';
      btn.appendChild(check);
      selectedNode = btn;
    }

    btn.addEventListener('mouseenter', () => {
      _setAIModelActiveIndex(idx, false);
    });
    btn.addEventListener('click', (e) => {
      e.stopPropagation();
      selectAIModel(item.value);
    });
    listEl.appendChild(btn);
  });
  if (scrollToSelected && selectedNode) {
    selectedNode.scrollIntoView({ block: 'nearest' });
  }
}

function _setAIModelActiveIndex(idx, scroll = true) {
  const listEl = document.getElementById('aiModelList');
  if (!listEl || !_aiModelFiltered.length) return;
  const next = Math.max(0, Math.min(_aiModelFiltered.length - 1, idx));
  _aiModelActiveIdx = next;
  const items = listEl.querySelectorAll('.ai-model-item');
  items.forEach((el, i) => {
    if (i === next) {
      el.classList.add('is-active');
      if (scroll) el.scrollIntoView({ block: 'nearest' });
    } else {
      el.classList.remove('is-active');
    }
  });
}

function selectAIModel(value) {
  const sel = document.getElementById('aiModelSelect');
  if (sel) sel.value = value;
  _syncAIModelTrigger();
  closeAIModelMenu();
}

function openAIModelMenu() {
  const picker = document.getElementById('aiModelPicker');
  const menu = document.getElementById('aiModelMenu');
  const trigger = document.getElementById('aiModelTrigger');
  const searchEl = document.getElementById('aiModelSearch');
  if (!picker || !menu) return;
  _aiModelMenuOpen = true;
  picker.classList.add('open');
  menu.classList.remove('hidden');
  if (trigger) trigger.setAttribute('aria-expanded', 'true');
  if (searchEl) searchEl.value = '';
  _aiModelActiveIdx = -1;
  _renderAIModelList(true);
  if (searchEl) {
    requestAnimationFrame(() => searchEl.focus());
  }
}

function closeAIModelMenu(restoreFocus = false) {
  const picker = document.getElementById('aiModelPicker');
  const menu = document.getElementById('aiModelMenu');
  const trigger = document.getElementById('aiModelTrigger');
  _aiModelMenuOpen = false;
  if (picker) picker.classList.remove('open');
  if (menu) menu.classList.add('hidden');
  if (trigger) {
    trigger.setAttribute('aria-expanded', 'false');
    if (restoreFocus) trigger.focus();
  }
}

function toggleAIModelMenu() {
  if (_aiModelMenuOpen) closeAIModelMenu();
  else openAIModelMenu();
}

function onAIModelSearchInput() {
  _aiModelActiveIdx = 0;
  _renderAIModelList(false);
}

function onAIModelSearchKeydown(e) {
  if (e.key === 'Escape') {
    e.preventDefault();
    e.stopPropagation();
    closeAIModelMenu(true);
  } else if (e.key === 'ArrowDown') {
    e.preventDefault();
    _setAIModelActiveIndex(_aiModelActiveIdx + 1, true);
  } else if (e.key === 'ArrowUp') {
    e.preventDefault();
    _setAIModelActiveIndex(_aiModelActiveIdx - 1, true);
  } else if (e.key === 'Enter') {
    e.preventDefault();
    const item = _aiModelFiltered[_aiModelActiveIdx];
    if (item) selectAIModel(item.value);
  }
}

document.addEventListener('mousedown', (e) => {
  if (!_aiModelMenuOpen) return;
  const picker = document.getElementById('aiModelPicker');
  if (picker && !picker.contains(e.target)) {
    closeAIModelMenu();
  }
});

document.addEventListener('keydown', (e) => {
  if (_aiModelMenuOpen && e.key === 'Escape') {
    e.preventDefault();
    e.stopPropagation();
    closeAIModelMenu(true);
  }
}, true);

function onAIModelHubChange() {
  const hubSel = document.getElementById('aiModelHubSelect');
  const hub = hubSel?.value === 'github' ? 'github' : 'modelscope';
  if (location.protocol !== 'file:') {
    showToast(hub === 'modelscope' ? '已选择魔搭（浏览器预览不落盘）' : '已选择 GitHub（浏览器预览不落盘）');
    return;
  }
  studioBridge('studio://ai-set-model-hub?hub=' + encodeURIComponent(hub));
}

function onAIModelHubChanged(info) {
  if (!info) return;
  if (info.model_hub) _syncAIModelHubSelect(info.model_hub);
  if (info.message) showToast(info.message);
}

function requestAiCacheList() {
  const el = document.getElementById('aiCacheList');
  if (el) {
    el.classList.remove('hidden');
    el.innerHTML = '<div class="text-[11px] text-slate-500 px-1 py-1">加载中…</div>';
  }
  if (location.protocol !== 'file:') {
    if (el) el.innerHTML = '<div class="text-[11px] text-amber-300 px-1 py-1">请在桌面壳中查看缓存</div>';
    return;
  }
  studioBridge('studio://ai-cache-list');
}

function onAiCacheListed(info) {
  const el = document.getElementById('aiCacheList');
  if (!el) return;
  el.classList.remove('hidden');
  const list = (info && info.ok && Array.isArray(info.models)) ? info.models : [];
  if (!info || !info.ok) {
    el.innerHTML = `<div class="text-[11px] text-rose-400 px-1 py-1">${(info && info.message) || '加载失败'}</div>`;
    return;
  }
  if (!list.length) {
    el.innerHTML = `<div class="text-[11px] text-slate-500 px-1 py-1">${(info && info.message) || '暂无缓存'} · ${(info && info.root) || ''}</div>`;
    return;
  }
  el.innerHTML = list.map((m) => {
    const enc = encodeURIComponent(m.path || '');
    return `<div class="flex items-center gap-2 px-1.5 py-1 rounded bg-[#0B0F17] border border-slate-800 text-[11px]">
      <div class="min-w-0 flex-1">
        <div class="font-mono truncate text-slate-200">${String(m.name || '').replace(/</g, '&lt;')}</div>
        <div class="text-[10px] text-slate-500">${m.size_label || ''}</div>
      </div>
      <button type="button" class="text-slate-400 hover:text-white" onclick="studioBridge('studio://open-path?path=' + '${enc}')">打开</button>
      <button type="button" class="text-rose-400" data-path="${enc}" data-name="${String(m.name || '').replace(/"/g, '')}" onclick="deleteAiCacheItem(decodeURIComponent(this.dataset.path), this.dataset.name)">删除</button>
    </div>`;
  }).join('') + `<div class="text-[10px] text-slate-600 px-1 pt-1 truncate" title="${(info.root || '').replace(/"/g, '')}">${info.root || ''}</div>`;
}

async function deleteAiCacheItem(path, name) {
  const ok = await studioConfirm(`删除预标缓存「${name || path}」？下次推理会重新下载。`, {
    title: '删除 AI 缓存', okText: '删除', cancelText: '取消', danger: true,
  });
  if (!ok) return;
  studioBridge(`studio://ai-cache-delete?path=${encodeURIComponent(path)}`);
}

function onAiCacheDeleted(info) {
  showToast((info && info.message) || (info && info.ok ? '已删除' : '删除失败'));
}

function _aiConflictMode() {
  const el = document.getElementById('aiConflictMode');
  const v = String(el?.value || 'replace');
  return (v === 'append' || v === 'merge') ? v : 'replace';
}

function _boxIoU(a, b) {
  if (!a || !b) return 0;
  const ax2 = (Number(a.x) || 0) + (Number(a.w) || 0);
  const ay2 = (Number(a.y) || 0) + (Number(a.h) || 0);
  const bx2 = (Number(b.x) || 0) + (Number(b.w) || 0);
  const by2 = (Number(b.y) || 0) + (Number(b.h) || 0);
  const x1 = Math.max(Number(a.x) || 0, Number(b.x) || 0);
  const y1 = Math.max(Number(a.y) || 0, Number(b.y) || 0);
  const x2 = Math.min(ax2, bx2);
  const y2 = Math.min(ay2, by2);
  const iw = Math.max(0, x2 - x1);
  const ih = Math.max(0, y2 - y1);
  const inter = iw * ih;
  if (inter <= 0) return 0;
  const areaA = Math.max(0, Number(a.w) || 0) * Math.max(0, Number(a.h) || 0);
  const areaB = Math.max(0, Number(b.w) || 0) * Math.max(0, Number(b.h) || 0);
  const uni = areaA + areaB - inter;
  return uni > 0 ? inter / uni : 0;
}

function _isManualBox(b) {
  const src = String((b && b.source) || '');
  return !src || /人工|手动画|复制/.test(src) || src === 'manual';
}

/** Merge AI boxes into existing: drop new boxes overlapping kept ones (IoU≥0.45). */
function _mergeAiBoxes(existing, incoming, { iouThresh = 0.45 } = {}) {
  const kept = (Array.isArray(existing) ? existing : []).map((b) => ({ ...b }));
  const add = [];
  for (const nb of (Array.isArray(incoming) ? incoming : [])) {
    if (!nb) continue;
    const nbRect = !nb.type || nb.type === 'rect';
    if (!nbRect) { add.push(nb); continue; }
    let conflict = null;
    for (const ob of kept) {
      const obRect = !ob.type || ob.type === 'rect';
      if (!obRect) continue;
      if (_boxIoU(ob, nb) < iouThresh) continue;
      conflict = ob;
      break;
    }
    if (!conflict) {
      add.push(nb);
      continue;
    }
    // Prefer manual / higher confidence existing; otherwise replace with AI
    const oldConf = conflict.conf != null ? Number(conflict.conf) : 1;
    const newConf = nb.conf != null ? Number(nb.conf) : 0;
    if (_isManualBox(conflict) || oldConf >= newConf) continue;
    const idx = kept.indexOf(conflict);
    if (idx >= 0) kept.splice(idx, 1, nb);
  }
  return kept.concat(add);
}

function getAIInferPayload() {
  const sel = document.getElementById('aiModelSelect');
  const hubSel = document.getElementById('aiModelHubSelect');
  const conf = Number(document.getElementById('confSlider')?.value || 0.5);
  const conflict = _aiConflictMode();
  let paths = [];
  if (_aiInferMode === 'batch') {
    paths = frames.filter(f => f && f.path && !(f.boxes && f.boxes.length)).map(f => f.path);
  } else {
    const f = frames[currentIndex];
    if (f && f.path) paths = [f.path];
  }
  return {
    config_file: sel?.value || '',
    model_hub: hubSel?.value === 'github' ? 'github' : 'modelscope',
    conf,
    // backend still uses replace flag; client applies merge/append after
    replace: _aiInferMode === 'batch' ? true : conflict === 'replace',
    conflict,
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
  _aiDownloadPct = null;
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
  const waitTxt = _fmtAIWait(sec);
  // 只刷新等待时间；不改进度条、不轮换提示（避免闪烁）
  _setTextStable(elapsedEl, `已等待 ${waitTxt}`);

  const downloading = _aiDownloadPct != null || _aiLastPhase === '下载';
  if (downloading) {
    _setTextStable(hintEl, '显示真实下载百分比');
    _setTextStable(modalHint, '显示真实下载百分比');
    if (modalHint) modalHint.className = 'text-[10px] text-slate-500 h-4 leading-4 truncate';
    return;
  }

  // 加载阶段无字节进度：保持不定进度条，提示固定不轮换
  if (_aiIndeterminate || /加载|排队|提交|开始/i.test(_aiLastPhase || '') || silent > 4000) {
    if (!_aiIndeterminate) _setAIIndeterminate(true);
    const hint = silent > 12000
      ? '首次加载较久属正常，可关窗继续标注'
      : '进度条滑动表示仍在加载';
    _setTextStable(hintEl, hint);
    _setTextStable(modalHint, hint);
    if (modalHint) modalHint.className = 'text-[10px] text-slate-500 h-4 leading-4 truncate';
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
  _setTextStable(titleEl, title);
  _setTextStable(detailEl, detail);
  _setTextStable(phaseEl, phase);
  if (indeterminate != null) _setAIIndeterminate(indeterminate);
  if (!_aiIndeterminate && percent != null && Number.isFinite(Number(percent))) {
    const p = Math.max(0, Math.min(100, Math.round(Number(percent))));
    if (bar) bar.style.width = `${p}%`;
    if (pctEl) pctEl.textContent = `${p}%`;
  }
  if (dot) {
    const busy = tone === 'busy';
    dot.className = busy
      ? 'w-2.5 h-2.5 rounded-full bg-purple-400 animate-pulse shrink-0 ring-4 ring-purple-400/20'
      : tone === 'ok'
        ? 'w-2.5 h-2.5 rounded-full bg-emerald-400 shrink-0 ring-4 ring-emerald-400/20'
        : tone === 'empty'
          ? 'w-2.5 h-2.5 rounded-full bg-amber-400 shrink-0 ring-4 ring-amber-400/20'
          : 'w-2.5 h-2.5 rounded-full bg-rose-400 shrink-0 ring-4 ring-rose-400/20';
  }
}

function _setAIBusy(busy) {
  _aiInferBusy = !!busy;
  StudioUI.setBusy('aiRunBtn', busy, { cursor: false });
  _setAIToolbarBusy(busy);
  if (busy) {
    _aiDownloadPct = null;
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
    _aiDownloadPct = null;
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
    st.className = 'text-[11px] text-purple-300 h-4 leading-4 truncate';
    _setTextStable(st, statusText || '正在提交推理…');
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
    modalHint.className = 'text-[10px] text-purple-300/90 h-4 leading-4 truncate';
    _setTextStable(modalHint, '进度条滑动 = 仍在工作');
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
    st.className = 'text-[11px] text-purple-300 h-4 leading-4 truncate';
    _setTextStable(st, message);
  }
  // 显式 indeterminate 优先；下载有 pct 时必须走确定进度
  let indet = indeterminate === true;
  if (indeterminate === false) indet = false;
  else if (indeterminate == null) {
    indet = pct == null || (Number(pct) <= 0 && /加载|排队|提交|开始/i.test(phase || ''));
  }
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

  // 真实下载进度：主显示百分比 + 已下/总量，不用滑动假进度
  if (phase === 'download' || info.status === 'download') {
    const pct = Number(info.pct);
    const hasPct = Number.isFinite(pct) && pct >= 0;
    _aiDownloadPct = hasPct ? pct : (_aiDownloadPct != null ? _aiDownloadPct : 0);
    const dl = info.downloaded != null ? _fmtAIBytes(info.downloaded) : '';
    const tot = info.download_total ? _fmtAIBytes(info.download_total) : '';
    const sizePart = dl ? (tot ? `${dl} / ${tot}` : dl) : '';
    const label = hasPct
      ? `下载权重 ${Math.round(pct)}%${sizePart ? ` · ${sizePart}` : ''}`
      : '下载模型权重…';
    _syncAIStatusMessage(info.message || label, {
      pct: hasPct ? pct : undefined,
      label,
      phase: '下载',
      indeterminate: !hasPct || pct <= 0 && !info.download_total,
    });
    return;
  }

  // 加载心跳：若正在下载，忽略，避免盖掉真实百分比
  if (phase === 'load' || phase === 'loading' || info.status === 'loading') {
    if (_aiDownloadPct != null || info.heartbeat && _aiLastPhase === '下载') {
      return;
    }
    _aiDownloadPct = null;
    const wait = info.elapsed_sec != null ? ` · ${info.elapsed_sec}s` : '';
    _syncAIStatusMessage(info.message || '正在加载模型…', {
      pct: undefined,
      label: `加载模型${wait}`,
      phase: '加载',
      indeterminate: true,
    });
    return;
  }
  if (phase === 'load_done') {
    _aiDownloadPct = null;
    _syncAIStatusMessage(info.message || '模型已就绪，开始推理…', {
      pct: 100,
      label: '模型已就绪',
      phase: '就绪',
      indeterminate: false,
    });
    return;
  }
  if (info.status === 'frame_done' && info.frame) {
    const cur = info.current || 0;
    const total = info.total || 0;
    let pct = info.pct;
    if (pct == null && total) pct = Math.round((cur / total) * 100);
    _syncAIStatusMessage(info.message || `推理 ${cur}/${total}`, {
      pct: pct || 0,
      label: `推理 ${cur}/${total}`,
      phase: total ? `${cur}/${total}` : '推理',
      indeterminate: false,
    });
    const conflict = (_aiInferMode === 'batch')
      ? 'replace'
      : String(_aiConflictMode() || 'replace');
    const applied = _applyOneAIFrame(info.frame, conflict);
    if (applied) {
      _aiStreamedPaths.add(info.frame.path);
      let addedLabel = false;
      if (applied.newLabels.length) {
        const before = labels.length;
        mergeImportedLabels(applied.newLabels, true);
        if (labels.length !== before) addedLabel = true;
        if (typeof syncAllBoxColorsFromLabels === 'function') syncAllBoxColorsFromLabels();
      }
      if (applied.isCurrent && frames[currentIndex]?.boxes?.length && !selectedBoxId) {
        selectedBoxId = frames[currentIndex].boxes[frames[currentIndex].boxes.length - 1].id;
      }
      _scheduleAILiveRender({
        canvas: applied.isCurrent,
        labelsDirty: addedLabel || applied.boxCount > 0 || applied.aiEmptyChanged,
        thumbs: applied.boxCount > 0 || cur === total,
      });
    }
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
    _clearAILiveRender();
    _aiStreamedPaths.clear();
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
  _clearAILiveRender();
  _setAIBusy(false);
  _clearAIDockHideTimer();
  _clearAIPulse();
  _setAIIndeterminate(false);
  const runBtn = document.getElementById('aiRunBtn');
  if (runBtn) runBtn.textContent = '对当前帧预标';
  const modalHint = document.getElementById('aiProgressHint');
  if (modalHint) modalHint.className = 'text-[10px] text-slate-500 h-4 leading-4 truncate';
  const st = document.getElementById('aiInferStatus');
  if (!info || !info.ok) {
    _aiStreamedPaths.clear();
    const msg = (info && info.message) || 'AI 预标失败';
    if (st) {
      st.className = 'text-[11px] text-rose-400 h-4 leading-4 truncate';
      _setTextStable(st, msg);
    }
    _setAIProgress(0, '失败');
    _paintAIStatusDock({
      title: 'AI 预标失败',
      detail: msg,
      percent: 0,
      phase: '失败',
      tone: 'error',
      indeterminate: false,
    });
    _setTextStable(document.getElementById('aiDockHint'), '可打开设置重试');
    showToast(msg);
    _aiDockHideTimer = setTimeout(() => _showAIStatusDock(false), 8000);
    return;
  }
  const level = info.level || ((info.total_boxes || 0) > 0 ? 'ok' : 'empty');
  const byPath = new Map();
  (info.frames || []).forEach(r => { if (r && r.path) byPath.set(r.path, r); });
  // 批量空样本强制覆盖空帧；单帧按弹窗冲突策略
  const conflict = (_aiInferMode === 'batch')
    ? 'replace'
    : String(info.conflict || _aiConflictMode() || 'replace');
  let applied = 0;
  let boxCount = 0;
  // 只收录实际检出框上的类别，避免把模型全量 COCO 类灌进标签库
  const labelNames = [];
  frames.forEach(f => {
    if (!f || !f.path || !byPath.has(f.path)) return;
    const r = byPath.get(f.path);
    if (r.error) return;
    const boxes = Array.isArray(r.boxes) ? r.boxes : [];
    // 若已在推理过程中实时写入，不再重复追加（避免 append 模式双份框）
    if (_aiStreamedPaths.has(f.path)) {
      (f.boxes || []).forEach(b => { if (b && b.label) labelNames.push(b.label); });
      boxCount += boxes.length;
      applied += 1;
      return;
    }
    if (f.path === frames[currentIndex]?.path) pushHistory();
    if (conflict === 'merge') {
      f.boxes = _mergeAiBoxes(f.boxes || [], boxes);
    } else if (conflict === 'append') {
      f.boxes = (f.boxes || []).concat(boxes);
    } else {
      f.boxes = boxes;
    }
    f.aiEmpty = !(Array.isArray(f.boxes) && f.boxes.length > 0);
    (f.boxes || []).forEach(b => { if (b && b.label) labelNames.push(b.label); });
    boxCount += boxes.length;
    applied += 1;
  });
  _aiStreamedPaths.clear();
  mergeImportedLabels(labelNames, true);
  if (typeof syncAllBoxColorsFromLabels === 'function') syncAllBoxColorsFromLabels();
  if (frames[currentIndex]?.boxes?.length) {
    selectedBoxId = frames[currentIndex].boxes[frames[currentIndex].boxes.length - 1].id;
  }
  renderAll();
  renderDatasetGrid();
  const msg = info.message || (boxCount
    ? `AI 预标完成：${applied} 张，${boxCount} 框`
    : '未检测到目标');
  if (st) {
    st.className = level === 'ok'
      ? 'text-[11px] text-emerald-400 h-4 leading-4 truncate'
      : level === 'empty'
        ? 'text-[11px] text-amber-300 h-4 leading-4 truncate'
        : 'text-[11px] text-rose-400 h-4 leading-4 truncate';
    _setTextStable(st, msg);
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
  _setTextStable(
    document.getElementById('aiDockHint'),
    level === 'ok' ? '请人工确认后点「合格」' : '可调低置信度或换模型重试',
  );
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
