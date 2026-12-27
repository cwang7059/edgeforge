/** EdgeAI Studio — 共享：状态、桥接、Toast、StudioUI、导航、导入回写 */
const palette = ['#6366f1', '#f43f5e', '#10b981', '#f59e0b', '#06b6d4', '#a855f7'];
// 无默认假标签 / 假样本：导入后自行添加
let labels = [];
let activeLabel = '';
let frames = [];

let devices = [];
let _deployBusy = false;
let _probeDeviceId = null;

let currentIndex = 0, selectedBoxId = null, currentTool = 'draw', hideAllBoxes = false, zoomLevel = 1;
let currentFilter = 'all', dockSide = 'left', historyStack = [], playTimer = null;
// 训练域状态也挂在共享词法绑定上，经 StudioState 统一读写
let trainDataset = null;
let trainLastArtifact = null;
let trainGpuEnv = null;
let _studioDataVersion = 0;
let _lastAnnotateRenderSig = '';
let _bgPreloadStarted = false;
let _bgPreloadTimers = [];

function markStudioDataDirty() {
  _studioDataVersion += 1;
}
function _getDatasetRenderSig() {
  return `${_studioDataVersion}|${frames.length}`;
}
function _getAnnotateRenderSig() {
  const lb = typeof labelBrowseName !== 'undefined' ? (labelBrowseName || '') : '';
  return `${_studioDataVersion}|${frames.length}|${currentIndex}|${currentFilter}|${lb}|${selectedBoxId ?? ''}|${labels.length}`;
}

/**
 * 集中状态入口。新代码优先 `StudioState.x`；既有脚本继续用同名词法变量
 *（getter/setter 双向同步，避免多文件全局散落却无法观察）。
 */
const StudioState = {
  get palette() { return palette; },
  get labels() { return labels; },
  set labels(v) { labels = Array.isArray(v) ? v : []; },
  get activeLabel() { return activeLabel; },
  set activeLabel(v) { activeLabel = v || ''; },
  get frames() { return frames; },
  set frames(v) { frames = Array.isArray(v) ? v : []; },
  get devices() { return devices; },
  set devices(v) { devices = Array.isArray(v) ? v : []; },
  get currentIndex() { return currentIndex; },
  set currentIndex(v) { currentIndex = Math.max(0, Number(v) || 0); },
  get selectedBoxId() { return selectedBoxId; },
  set selectedBoxId(v) { selectedBoxId = v; },
  get currentTool() { return currentTool; },
  set currentTool(v) { currentTool = v || 'draw'; },
  get hideAllBoxes() { return hideAllBoxes; },
  set hideAllBoxes(v) { hideAllBoxes = !!v; },
  get zoomLevel() { return zoomLevel; },
  set zoomLevel(v) { zoomLevel = Number(v) || 1; },
  get currentFilter() { return currentFilter; },
  set currentFilter(v) { currentFilter = v || 'all'; },
  get dockSide() { return dockSide; },
  set dockSide(v) { dockSide = v === 'right' ? 'right' : 'left'; },
  get historyStack() { return historyStack; },
  set historyStack(v) { historyStack = Array.isArray(v) ? v : []; },
  get playTimer() { return playTimer; },
  set playTimer(v) { playTimer = v; },
  get trainDataset() { return trainDataset; },
  set trainDataset(v) { trainDataset = v || null; },
  get trainLastArtifact() { return trainLastArtifact; },
  set trainLastArtifact(v) { trainLastArtifact = v || null; },
  get trainGpuEnv() { return trainGpuEnv; },
  set trainGpuEnv(v) { trainGpuEnv = v || null; },
  snapshot() {
    return {
      frameCount: frames.length,
      labelCount: labels.length,
      deviceCount: devices.length,
      currentIndex,
      tool: currentTool,
      hasTrainDataset: !!(trainDataset && trainDataset.data_yaml),
      hasArtifact: !!(trainLastArtifact && trainLastArtifact.save_dir),
    };
  }
};

function closeModal(id) {
  if (id === 'aiModal' && typeof closeAIModelMenu === 'function') closeAIModelMenu();
  document.getElementById(id).classList.add('hidden');
}

/** 关闭前任务摘要：有进行中任务或已导入样本时需二次确认 */
function buildStudioCloseSummary() {
  const list = Array.isArray(frames) ? frames : [];
  const nFrames = list.length;
  let nBoxes = 0;
  let nPass = 0;
  let nReject = 0;
  let nPending = 0;
  list.forEach((f) => {
    nBoxes += (f.boxes || []).length;
    const s = f.status || 'pending';
    if (s === 'pass') nPass += 1;
    else if (s === 'reject') nReject += 1;
    else nPending += 1;
  });
  const nLabels = Array.isArray(labels) ? labels.length : 0;
  const busy = [];
  if (typeof _trainBusy !== 'undefined' && _trainBusy) busy.push('模型训练进行中');
  if (typeof _exportingYolo !== 'undefined' && _exportingYolo) busy.push('正在导出 YOLO 工程');
  if (typeof _savingLabels !== 'undefined' && _savingLabels) busy.push('正在保存标注文件');
  if (typeof _deployBusy !== 'undefined' && _deployBusy) busy.push('端侧部署进行中');
  if (typeof _aiInferBusy !== 'undefined' && _aiInferBusy) busy.push('AI 预标注进行中');

  const lines = [];
  if (busy.length) {
    lines.push('当前仍有进行中的任务：');
    busy.forEach((b) => lines.push(`· ${b}`));
    lines.push('');
    lines.push('强行关闭可能中断上述任务。');
    lines.push('');
  }
  if (nFrames > 0) {
    lines.push('当前工作台内容：');
    lines.push(`· 样本 ${nFrames} 张 · 标注框 ${nBoxes} 个 · 标签 ${nLabels} 个`);
    lines.push(`· 质检：合格 ${nPass} · 不合格 ${nReject} · 未验收 ${nPending}`);
    lines.push('');
    lines.push('关闭后可在下次启动时选择恢复草稿（桌面壳导入的样本）。');
    lines.push('');
  } else if (!busy.length) {
    lines.push('当前工作台空闲，没有进行中的任务。');
    lines.push('');
  }
  lines.push(busy.length ? '确定仍要退出吗？' : '确定退出 EdgeAI Studio 吗？');
  return {
    title: busy.length ? '任务进行中 · 确认退出' : (nFrames > 0 ? '确认退出' : '退出软件'),
    okText: busy.length ? '仍要退出' : '退出',
    cancelText: '继续工作',
    danger: true,
    message: lines.join('\n'),
  };
}

let _studioCloseConfirming = false;
async function onStudioCloseRequest() {
  if (_studioCloseConfirming) return;
  _studioCloseConfirming = true;
  try {
    const summary = buildStudioCloseSummary();
    showToast(summary.title);
    const ok = await studioConfirm(summary.message, {
      title: summary.title,
      okText: summary.okText,
      cancelText: summary.cancelText,
      danger: summary.danger,
    });
    if (!ok) return;
    // 先退出：勿先 session-save（大样本 JSON 会卡住，且会抢掉 close-confirmed 导航）
    studioBridge('studio://close-confirmed');
  } finally {
    _studioCloseConfirming = false;
  }
}
function openImportModal() { document.getElementById('importModal').classList.remove('hidden'); }
let _studioBridgeFrame = null;
function studioBridge(url) {
  // 加时间戳：同一 studio:// 连续点击也能再次触发
  // 优先主框架 location（部分 Qt WebEngine 对 iframe 自定义协议拦截不全）
  const u = String(url || '');
  const sep = u.includes('?') ? '&' : '?';
  const full = u + sep + '_ts=' + Date.now();
  try {
    window.location.href = full;
  } catch (err) {
    console.warn('[studioBridge] location failed', err);
  }
  try {
    if (!_studioBridgeFrame) {
      _studioBridgeFrame = document.createElement('iframe');
      _studioBridgeFrame.setAttribute('aria-hidden', 'true');
      _studioBridgeFrame.style.cssText = 'position:fixed;width:0;height:0;border:0;opacity:0;pointer-events:none;left:-9999px;top:-9999px';
      document.body.appendChild(_studioBridgeFrame);
    }
    _studioBridgeFrame.src = full;
  } catch (err2) {
    console.warn('[studioBridge] iframe failed', err2);
  }
}
function beginImportWaiting(detail) {
  showImportProgress({ total: 1 });
  StudioUI.setProgress(_importProgressRefs, {
    title: '准备导入',
    count: '—',
    percent: 8,
    pctText: '…',
    detail: detail || '请在系统对话框中选择…'
  });
}
function studioImportImages() {
  const mode = document.getElementById('importMode')?.value || 'replace';
  closeModal('importModal');
  beginImportWaiting('请选择要导入的图片…');
  studioBridge('studio://import-images?mode=' + encodeURIComponent(mode));
}
function studioImportFolder() {
  closeModal('importModal');
  beginImportWaiting('请选择图片文件夹…');
  studioBridge('studio://import-folder');
}
function studioImportVideo() {
  const mode = document.getElementById('importMode')?.value || 'replace';
  closeModal('importModal');
  if (location.protocol !== 'file:') {
    showToast('请在桌面壳中导入视频并抽帧');
    return;
  }
  beginImportWaiting('请选择视频文件…');
  studioBridge('studio://import-video?mode=' + encodeURIComponent(mode));
}
function openExportModal() { document.getElementById('exportModal').classList.remove('hidden'); }
function openAIModal() {
  document.getElementById('aiModal').classList.remove('hidden');
  const st = document.getElementById('aiInferStatus');
  // 推理中打开设置：不打断后台，并立刻恢复「仍在工作」的进度感知
  if (typeof _aiInferBusy !== 'undefined' && _aiInferBusy) {
    StudioUI.setProgress(_aiProgressRefs, { show: true, pctText: '…' });
    if (typeof _setAIIndeterminate === 'function') _setAIIndeterminate(true);
    const hint = document.getElementById('aiProgressHint');
    if (hint) {
      hint.className = 'text-[10px] text-purple-300/90 h-4 leading-4 truncate';
      hint.textContent = '任务仍在后台 · 进度条滑动表示未卡住';
      hint.title = hint.textContent;
    }
    if (st && !(st.textContent || '').trim()) {
      st.className = 'text-[11px] text-purple-300 h-4 leading-4 truncate';
      st.textContent = '推理进行中…可关窗继续标注';
      st.title = st.textContent;
    }
    return;
  }
  if (typeof _aiModelsLoaded !== 'undefined' && _aiModelsLoaded) return;
  if (st) st.textContent = '正在拉取 AnyLabeling 模型列表…';
  if (typeof preloadAIModels === 'function') preloadAIModels();
  else studioBridge('studio://ai-models');
}
function openShortcutModal() { document.getElementById('shortcutModal').classList.remove('hidden'); }
function toggleTheme() {
  document.body.classList.toggle('light-theme');
  const light = document.body.classList.contains('light-theme');
  const btn = document.getElementById('themeToggleBtn');
  if (btn) btn.title = light ? '切换为深色主题' : '切换为浅色主题';
}

function showToast(msg) {
  const t = document.getElementById('toast');
  t.textContent = msg;
  t.classList.remove('hidden');
  setTimeout(() => t.classList.add('hidden'), 2600);
}

/** 与主界面一致的确认/输入/选色（替代系统 prompt / confirm / 颜色对话框） */
let _studioDialogResolver = null;
let _studioColorResolver = null;
let _studioColorTakenMap = {};
const _STUDIO_COLOR_SWATCHES = [
  '#6366f1', '#818cf8', '#3b82f6', '#06b6d4', '#14b8a6', '#10b981', '#22c55e', '#84cc16',
  '#f59e0b', '#f97316', '#ef4444', '#f43f5e', '#ec4899', '#a855f7', '#8b5cf6', '#64748b',
  '#e2e8f0', '#94a3b8', '#475569', '#1e293b', '#0f172a', '#ffffff', '#000000', '#fbbf24',
];

function _normalizeHexColor(raw, fallback = '#6366f1') {
  let s = String(raw || '').trim();
  if (!s) return fallback;
  if (s[0] !== '#') s = `#${s}`;
  if (/^#[0-9a-fA-F]{3}$/.test(s)) {
    s = `#${s[1]}${s[1]}${s[2]}${s[2]}${s[3]}${s[3]}`;
  }
  return /^#[0-9a-fA-F]{6}$/.test(s) ? s.toLowerCase() : fallback;
}

function _studioDialogHideInputs() {
  const input = document.getElementById('studioDialogInput');
  const ta = document.getElementById('studioDialogTextarea');
  if (input) { input.classList.add('hidden'); input.value = ''; }
  if (ta) { ta.classList.add('hidden'); ta.value = ''; }
}

function _studioDialogIsPrompt() {
  const input = document.getElementById('studioDialogInput');
  const ta = document.getElementById('studioDialogTextarea');
  return (input && !input.classList.contains('hidden')) || (ta && !ta.classList.contains('hidden'));
}

function _studioDialogPromptValue() {
  const ta = document.getElementById('studioDialogTextarea');
  if (ta && !ta.classList.contains('hidden')) return ta.value;
  const input = document.getElementById('studioDialogInput');
  return input ? input.value : '';
}

function _studioDialogFinish(value) {
  const modal = document.getElementById('studioDialogModal');
  if (modal) modal.classList.add('hidden');
  _studioDialogHideInputs();
  const resolve = _studioDialogResolver;
  _studioDialogResolver = null;
  if (resolve) resolve(value);
}

function _studioDialogOk() {
  _studioDialogFinish(_studioDialogIsPrompt() ? _studioDialogPromptValue() : true);
}

function _studioDialogCancel() {
  _studioDialogFinish(_studioDialogIsPrompt() ? null : false);
}

function studioConfirm(message, { title = '请确认', okText = '确定', cancelText = '取消', danger = false } = {}) {
  return new Promise((resolve) => {
    _studioDialogResolver = resolve;
    const modal = document.getElementById('studioDialogModal');
    const titleEl = document.getElementById('studioDialogTitle');
    const msgEl = document.getElementById('studioDialogMessage');
    const okBtn = document.getElementById('studioDialogOkBtn');
    const cancelBtn = document.getElementById('studioDialogCancelBtn');
    if (!modal || !msgEl) { resolve(window.confirm(String(message || ''))); return; }
    if (titleEl) titleEl.textContent = title;
    msgEl.textContent = String(message || '');
    _studioDialogHideInputs();
    if (cancelBtn) { cancelBtn.textContent = cancelText; cancelBtn.classList.remove('hidden'); }
    if (okBtn) {
      okBtn.textContent = okText;
      okBtn.className = danger
        ? 'px-4 py-1.5 rounded-lg bg-rose-600 hover:bg-rose-500 text-white font-medium transition'
        : 'px-4 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-500 text-white font-medium transition';
    }
    modal.classList.remove('hidden');
  });
}

function studioPrompt(message, defaultValue = '', { title = '请输入', okText = '确定', cancelText = '取消', multiline = false } = {}) {
  return new Promise((resolve) => {
    _studioDialogResolver = resolve;
    const modal = document.getElementById('studioDialogModal');
    const titleEl = document.getElementById('studioDialogTitle');
    const msgEl = document.getElementById('studioDialogMessage');
    const input = document.getElementById('studioDialogInput');
    const ta = document.getElementById('studioDialogTextarea');
    const okBtn = document.getElementById('studioDialogOkBtn');
    const cancelBtn = document.getElementById('studioDialogCancelBtn');
    if (!modal || (!input && !ta)) { resolve(window.prompt(String(message || ''), defaultValue)); return; }
    if (titleEl) titleEl.textContent = title;
    if (msgEl) msgEl.textContent = String(message || '');
    _studioDialogHideInputs();
    const val = defaultValue == null ? '' : String(defaultValue);
    const field = multiline && ta ? ta : input;
    if (field) {
      field.classList.remove('hidden');
      field.value = val;
    }
    if (cancelBtn) { cancelBtn.textContent = cancelText; cancelBtn.classList.remove('hidden'); }
    if (okBtn) {
      okBtn.textContent = okText;
      okBtn.className = 'px-4 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-500 text-white font-medium transition';
    }
    modal.classList.remove('hidden');
    setTimeout(() => {
      if (!field) return;
      field.focus();
      if (typeof field.select === 'function') field.select();
    }, 30);
  });
}

function _studioColorFinish(value) {
  const modal = document.getElementById('studioColorModal');
  if (modal) modal.classList.add('hidden');
  _studioColorTakenMap = {};
  const resolve = _studioColorResolver;
  _studioColorResolver = null;
  if (resolve) resolve(value);
}

function _studioColorSet(hex) {
  const color = _normalizeHexColor(hex);
  const preview = document.getElementById('studioColorPreview');
  const input = document.getElementById('studioColorHex');
  if (preview) preview.style.background = color;
  if (input && document.activeElement !== input) input.value = color;
  const wrap = document.getElementById('studioColorSwatches');
  if (wrap) {
    [...wrap.querySelectorAll('[data-swatch]')].forEach((btn) => {
      const on = (btn.getAttribute('data-swatch') || '').toLowerCase() === color;
      btn.classList.toggle('ring-2', on);
      btn.classList.toggle('ring-white', on);
      btn.classList.toggle('ring-offset-1', on);
      btn.classList.toggle('ring-offset-[#111827]', on);
    });
  }
}

function _studioColorOnHexInput() {
  const input = document.getElementById('studioColorHex');
  if (!input) return;
  const raw = input.value.trim();
  if (/^#?[0-9a-fA-F]{6}$/.test(raw) || /^#?[0-9a-fA-F]{3}$/.test(raw)) {
    _studioColorSet(_normalizeHexColor(raw));
  }
}

function _studioColorOk() {
  const input = document.getElementById('studioColorHex');
  const hex = _normalizeHexColor(input?.value);
  const owner = _studioColorTakenMap[hex];
  if (owner) {
    showToast(`颜色已被「${owner}」占用，请换一个`);
    return;
  }
  _studioColorFinish(hex);
}

function _studioColorCancel() {
  _studioColorTakenMap = {};
  _studioColorFinish(null);
}

function studioPickColor(current = '#6366f1', { title = '选择颜色', takenMap = null } = {}) {
  return new Promise((resolve) => {
    _studioColorResolver = resolve;
    const modal = document.getElementById('studioColorModal');
    const titleEl = modal?.querySelector('.font-semibold');
    const wrap = document.getElementById('studioColorSwatches');
    if (!modal || !wrap) { resolve(_normalizeHexColor(current)); return; }
    if (titleEl) titleEl.textContent = title;
    const initial = _normalizeHexColor(current);
    const taken = takenMap && typeof takenMap === 'object' ? takenMap : {};
    _studioColorTakenMap = taken;
    const hint = document.getElementById('studioColorTakenHint');
    if (hint) hint.classList.toggle('hidden', !Object.keys(taken).length);
    const colors = [...new Set([initial, ..._STUDIO_COLOR_SWATCHES, ...(typeof palette !== 'undefined' ? palette : [])])];
    wrap.innerHTML = colors.map((c) => {
      const hex = _normalizeHexColor(c);
      const owner = taken[hex];
      const busy = !!owner;
      if (busy) {
        return `<button type="button" data-swatch="${hex}" disabled title="已被「${String(owner).replace(/"/g, '')}」占用" class="w-7 h-7 rounded-md border border-slate-700 opacity-35 cursor-not-allowed relative" style="background:${hex}"><span class="absolute inset-0 flex items-center justify-center text-[9px] text-white/90 drop-shadow">✕</span></button>`;
      }
      return `<button type="button" data-swatch="${hex}" title="${hex}" class="w-7 h-7 rounded-md border border-slate-600 hover:scale-110 transition" style="background:${hex}" onclick="_studioColorSet('${hex}')"></button>`;
    }).join('');
    // 若当前色已被占用，自动切到第一个空闲色预览
    const preview = taken[initial]
      ? (colors.map((c) => _normalizeHexColor(c)).find((h) => !taken[h]) || initial)
      : initial;
    _studioColorSet(preview);
    modal.classList.remove('hidden');
    setTimeout(() => document.getElementById('studioColorHex')?.focus(), 30);
  });
}

document.addEventListener('keydown', (e) => {
  const dialog = document.getElementById('studioDialogModal');
  const color = document.getElementById('studioColorModal');
  const dialogOpen = dialog && !dialog.classList.contains('hidden');
  const colorOpen = color && !color.classList.contains('hidden');
  if (!dialogOpen && !colorOpen) return;
  if (e.key === 'Escape') {
    e.preventDefault();
    if (colorOpen) _studioColorCancel();
    else _studioDialogCancel();
  } else if (e.key === 'Enter' && !e.shiftKey) {
    const tag = (e.target && e.target.tagName) || '';
    if (tag === 'TEXTAREA') return;
    e.preventDefault();
    if (colorOpen) _studioColorOk();
    else _studioDialogOk();
  }
});

/** Shared busy / progress helpers — import · train · deploy · AI */
const StudioUI = {
  el(idOrEl) {
    if (!idOrEl) return null;
    return typeof idOrEl === 'string' ? document.getElementById(idOrEl) : idOrEl;
  },
  setBusy(btn, busy, opts) {
    const el = this.el(btn);
    if (!el) return null;
    const on = !!busy;
    const o = opts || {};
    const dim = on || !!o.dim;
    if (!o.softOnly) el.disabled = on;
    el.classList.toggle('opacity-60', dim);
    if (o.cursor !== false) el.classList.toggle('cursor-not-allowed', dim);
    if (o.label != null) el.textContent = o.label;
    if (o.title != null) el.title = o.title;
    return el;
  },
  setProgress(refs, state) {
    const r = refs || {};
    const s = state || {};
    const wrap = this.el(r.wrap);
    if (wrap && s.show != null) wrap.classList.toggle('hidden', !s.show);
    if (s.percent != null && Number.isFinite(Number(s.percent))) {
      const p = Math.max(0, Math.min(100, Math.round(Number(s.percent))));
      const bar = this.el(r.bar);
      const pct = this.el(r.pct);
      const w = `${p}%`;
      if (bar && bar.style.width !== w) bar.style.width = w;
      if (pct && s.pctText == null && pct.textContent !== w) pct.textContent = w;
    }
    if (s.pctText != null) {
      const pct = this.el(r.pct);
      if (pct) pct.textContent = s.pctText;
    }
    if (s.detail != null) {
      const detail = this.el(r.detail);
      if (detail && detail.textContent !== s.detail) detail.textContent = s.detail;
    }
    if (s.title != null) {
      const title = this.el(r.title);
      if (title && title.textContent !== s.title) title.textContent = s.title;
    }
    if (s.count != null) {
      const count = this.el(r.count);
      if (count && count.textContent !== s.count) count.textContent = s.count;
    }
    if (s.label != null) {
      const label = this.el(r.label);
      if (label && label.textContent !== s.label) label.textContent = s.label;
    }
    return this;
  }
};

const _importProgressRefs = {
  wrap: 'importProgressModal',
  bar: 'importProgressBar',
  pct: 'importProgressPct',
  detail: 'importProgressDetail',
  title: 'importProgressTitle',
  count: 'importProgressCount'
};
const _aiProgressRefs = {
  wrap: 'aiProgressWrap',
  bar: 'aiProgressBar',
  pct: 'aiProgressPct',
  label: 'aiProgressLabel'
};
const _trainFixProgressRefs = {
  wrap: 'trainFixProgressWrap',
  bar: 'trainFixProgressBar',
  pct: 'trainFixProgressPct',
  label: 'trainFixProgressLabel'
};
const _trainProgressRefs = {
  bar: 'trainProgressBar'
};
const _deployProgressRefs = {
  wrap: 'deployProgressCard',
  bar: 'deployBar',
  pct: 'deployPercent',
  detail: 'deployStepText'
};

let _importProgressShown = false;

function showImportProgress(info) {
  const total = Number((info && info.total) || 0);
  const dot = document.getElementById('importProgressDot');
  StudioUI.setProgress(_importProgressRefs, {
    show: true,
    title: '正在导入 / 抽帧',
    count: `0 / ${total}`,
    percent: 0,
    detail: '准备中…'
  });
  if (dot && (dot.className.indexOf('bg-blue-500') < 0 || !_importProgressShown)) {
    dot.className = 'w-2.5 h-2.5 rounded-full bg-blue-500 animate-pulse shrink-0';
  }
  _importProgressShown = true;
}

function hideImportProgress() {
  StudioUI.setProgress(_importProgressRefs, { show: false });
  _importProgressShown = false;
}

function onImportProgress(info) {
  if (!info) return;
  const status = info.status || 'progress';
  const total = Math.max(0, Number(info.total) || 0);
  const current = Math.max(0, Number(info.current) || 0);
  if (status === 'start') {
    if (total <= 0) { hideImportProgress(); return; }
    // 已在显示时只更新总数，避免整面板重置造成闪烁
    if (_importProgressShown) {
      StudioUI.setProgress(_importProgressRefs, {
        count: `0 / ${total}`,
        title: '正在导入素材'
      });
      return;
    }
    showImportProgress({ total, mode: info.mode });
    return;
  }
  if (status === 'done' || status === 'error') {
    const dot = document.getElementById('importProgressDot');
    if (status === 'done') {
      StudioUI.setProgress(_importProgressRefs, {
        title: '导入完成',
        percent: 100,
        count: `${total} / ${total}`
      });
      if (dot) dot.className = 'w-2.5 h-2.5 rounded-full bg-emerald-500 shrink-0';
    } else {
      StudioUI.setProgress(_importProgressRefs, {
        title: '导入失败',
        detail: info.message || '导入过程出错'
      });
      if (dot) dot.className = 'w-2.5 h-2.5 rounded-full bg-rose-500 shrink-0';
    }
    return;
  }
  const modal = document.getElementById('importProgressModal');
  if (modal && modal.classList.contains('hidden') && total > 0) showImportProgress({ total });
  const pct = total ? Math.min(100, Math.round((current / total) * 100)) : 0;
  const name = info.name || '';
  const phase = info.phase || 'image';
  const labeled = Number(info.labeled) || 0;
  let detail;
  if (info.message) detail = info.message;
  else if (phase === 'video') detail = `视频抽帧 · ${name}` + (labeled ? ` · 已存 ${labeled} 张` : '');
  else if (phase === 'scan') detail = `扫描文件夹 · ${name}`;
  else if (phase === 'json') detail = `读取标注 · ${name}`;
  else detail = `加载图像 · ${name}`;
  if (!info.message && labeled > 0 && phase !== 'video' && phase !== 'scan') detail += ` · 已标注 ${labeled}`;
  let title = '正在导入素材';
  if (phase === 'video') title = '正在视频抽帧';
  else if (phase === 'scan') title = '正在扫描文件夹';
  else if (phase === 'json') title = '正在读取标注';
  StudioUI.setProgress(_importProgressRefs, {
    count: `${current} / ${total}`,
    percent: pct,
    title,
    detail: detail || '处理中…'
  });
}

// 单页轻量预热（供后台错峰队列与导航 Hover 共用，幂等不重复发桥接请求）
function preloadPage(pageId) {
  if (pageId === 'train') {
    if (typeof refreshGpuEnv === 'function') refreshGpuEnv({ ifNeeded: true });
    return;
  }
  if (pageId === 'deploy') {
    if (typeof syncDeployArtifactUI === 'function') syncDeployArtifactUI();
    if (typeof loadDevicesFromShell === 'function') loadDevicesFromShell({ ifNeeded: true });
    return;
  }
  if (pageId === 'dataset') {
    if (typeof requestExportedDatasetsList === 'function') requestExportedDatasetsList({ ifNeeded: true });
    if (typeof renderDatasetGrid === 'function' && typeof _lastDatasetRenderSig !== 'undefined' && _lastDatasetRenderSig !== _getDatasetRenderSig()) {
      renderDatasetGrid();
    }
    return;
  }
  if (pageId === 'annotate') {
    if (typeof preloadAIModels === 'function') preloadAIModels();
  }
}

// 首屏就绪后后台错峰预热各页数据（studioBridge 基于 location/单 iframe，必须串行错峰避免覆盖）
function startBackgroundPreload() {
  if (_bgPreloadStarted) return;
  _bgPreloadStarted = true;
  const queue = ['train', 'deploy', 'dataset', 'annotate'];
  queue.forEach((pageId, idx) => {
    const tid = setTimeout(() => {
      const pageEl = document.getElementById(`page-${pageId}`);
      // 仅对当前未展示的页面静默预热（或 AI 模型列表预热）
      if (!pageEl || pageEl.classList.contains('hidden') || pageId === 'annotate') {
        preloadPage(pageId);
      }
    }, 500 + idx * 300);
    _bgPreloadTimers.push(tid);
  });
}

// 始终使用本页 HTML 界面；标注能力由壳在后台对接
function switchPage(pageId, fromShell, opts) {
  const skipRender = !!(opts && opts.skipRender);
  if (playTimer) togglePlaySequence();
  ['dataset', 'annotate', 'train', 'deploy'].forEach(p => {
    const el = document.getElementById(`page-${p}`);
    const on = p === pageId;
    el.classList.toggle('hidden', !on);
    el.classList.toggle('flex', on);
    const nav = document.getElementById(`nav-${p}`);
    if (!nav) return;
    nav.className = p === pageId
      ? 'px-2.5 py-1 rounded-md bg-blue-600 text-white font-medium shadow-sm transition cursor-pointer whitespace-nowrap'
      : 'px-2.5 py-1 rounded-md text-slate-400 hover:text-blue-400 transition cursor-pointer whitespace-nowrap flex items-center gap-1';
  });
  // 底栏快捷键仅标注页有意义（须去掉 sm:flex，否则仍会显示）
  const hintEl = document.getElementById('annotateFooterHints');
  if (hintEl) {
    hintEl.className = pageId === 'annotate'
      ? 'hidden sm:flex items-center gap-3'
      : 'hidden';
  }
  // 分栏拖拽 / 质检按钮必须在 skipRender 时也初始化（导入进标注页会 skipRender）
  if (pageId === 'annotate') {
    if (typeof initAnnotateSplit === 'function') initAnnotateSplit();
    if (typeof initQcStatusButtons === 'function') initQcStatusButtons();
  }
  if (skipRender) return;
  if (pageId === 'dataset') {
    if (typeof switchDatasetTab === 'function') {
      switchDatasetTab(typeof _datasetTab !== 'undefined' ? _datasetTab : 'samples', { ifNeeded: true });
    } else {
      if (typeof _lastDatasetRenderSig === 'undefined' || _lastDatasetRenderSig !== _getDatasetRenderSig()) {
        renderDatasetGrid();
      }
      if (typeof requestExportedDatasetsList === 'function') requestExportedDatasetsList({ ifNeeded: true });
    }
  }
  if (pageId === 'annotate') {
    if (_lastAnnotateRenderSig !== _getAnnotateRenderSig()) {
      renderAll();
    }
    requestAnimationFrame(() => fitAnnotateCanvas());
  }
  if (pageId === 'train') {
    initTrainSplit();
    refreshGpuEnv({ ifNeeded: true });
  }
  if (pageId === 'deploy') {
    syncDeployArtifactUI();
    loadDevicesFromShell({ ifNeeded: true });
    renderDevices();
  }
}

// 壳导入图片/文件夹后回写到本页队列并进入标注页（附带同名 JSON 标注）
function mergeImportedLabels(names, silent) {
  const list = Array.isArray(names) ? names : [];
  list.forEach(name => {
    const n = String(name || '').trim();
    if (!n || labels.some(l => l.name === n)) return;
    labels.push({ name: n, color: palette[labels.length % palette.length], visible: true });
  });
  if (!activeLabel && labels.length) activeLabel = labels[0].name;
  if (!silent) renderLabelsList();
}

function onStudioImagesImported(payload) {
  const mode = (payload && payload.mode) || 'replace';
  const files = (payload && payload.files) || [];
  const base = mode === 'append' ? frames.length : 0;
  if (mode !== 'append') labels = [];
  const labelNames = [...(payload && payload.labels || [])];
  const added = files.map((f, i) => {
    const boxes = Array.isArray(f.boxes) ? f.boxes : [];
    boxes.forEach(b => { if (b && b.label) labelNames.push(b.label); });
    return {
      id: base + i + 1,
      shortName: String(f.name || '').slice(0, 12) || `img_${base + i + 1}`,
      fullName: f.name || f.path || `image_${base + i + 1}`,
      // 质检状态只认 JSON.checked；有框 ≠ 合格
      status: (f.status === 'pass' || f.status === 'reject' || f.status === 'pending')
        ? f.status
        : 'pending',
      imgUrl: f.url || '',
      path: f.path || '',
      vlmText: '',
      note: '',
      boxes
    };
  });
  mergeImportedLabels(labelNames, true);
  if (!added.length) {
    hideImportProgress();
    showToast('未导入到图像');
    return;
  }
  frames = mode === 'append' ? frames.concat(added) : added;
  markStudioDataDirty();
  currentIndex = mode === 'append' ? Math.min(currentIndex, frames.length - 1) : 0;
  if (mode !== 'append') currentIndex = 0;
  if (typeof syncAllBoxColorsFromLabels === 'function') syncAllBoxColorsFromLabels();
  // 先铺好标注页内容，再关进度层，避免「空白闪一下」
  switchPage('annotate', true, { skipRender: true });
  selectFrame(currentIndex);
  const labeled = added.filter(f => f.boxes.length).length;
  const toastMsg = labeled
    ? `已导入 ${added.length} 张图像，其中 ${labeled} 张加载了 JSON 标注`
    : `已导入 ${added.length} 张图像（未找到同名 JSON）`;
  requestAnimationFrame(() => {
    hideImportProgress();
    showToast(toastMsg);
    // 数据集页不在前台，延后填网格，避免与标注首屏抢一次重排
    setTimeout(() => { try { renderDatasetGrid(); } catch (_) {} }, 0);
    if (typeof scheduleSessionSave === 'function') scheduleSessionSave(true);
  });
}
