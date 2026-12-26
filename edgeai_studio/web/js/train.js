/** EdgeAI Studio — 训练页：环境、曲线、开训进度 */
let _trainBusy = false;
let trainDataset = null;
let trainLastArtifact = null;
let trainGpuEnv = null;
// 真训练曲线点：{ epoch, map50, box_loss }
let trainCurvePts = [];

const _TRAIN_SPLIT_KEY = 'edgeai.trainSplitLeftPx';
const _TRAIN_SPLIT_DEFAULT = 360;
let _trainSplitBound = false;

function _trainSplitApply(px) {
  const split = document.getElementById('trainSplit');
  if (!split) return;
  const n = Math.round(Number(px) || _TRAIN_SPLIT_DEFAULT);
  split.style.setProperty('--train-split-left', `${n}px`);
}

function _trainSplitLoad() {
  try {
    const raw = localStorage.getItem(_TRAIN_SPLIT_KEY);
    const n = raw != null ? parseInt(raw, 10) : _TRAIN_SPLIT_DEFAULT;
    _trainSplitApply(Number.isFinite(n) ? n : _TRAIN_SPLIT_DEFAULT);
  } catch (_) {
    _trainSplitApply(_TRAIN_SPLIT_DEFAULT);
  }
}

function _trainSplitSave(px) {
  try { localStorage.setItem(_TRAIN_SPLIT_KEY, String(Math.round(px))); } catch (_) { /* ignore */ }
}

function initTrainSplit() {
  const split = document.getElementById('trainSplit');
  const gutter = document.getElementById('trainSplitGutter');
  const aside = document.getElementById('trainSplitAside');
  if (!split || !gutter || !aside || _trainSplitBound) return;
  _trainSplitBound = true;
  _trainSplitLoad();

  let dragging = false;
  let startX = 0;
  let startW = 0;

  const onMove = (clientX) => {
    if (!dragging) return;
    const rect = split.getBoundingClientRect();
    const gutterW = gutter.getBoundingClientRect().width || 10;
    const minL = 280;
    const minR = 320;
    const maxL = Math.max(minL, rect.width - gutterW - minR);
    const next = Math.min(maxL, Math.max(minL, startW + (clientX - startX)));
    _trainSplitApply(next);
  };

  const stop = () => {
    if (!dragging) return;
    dragging = false;
    gutter.classList.remove('is-dragging');
    document.body.classList.remove('train-split-dragging');
    const w = aside.getBoundingClientRect().width;
    if (w > 0) _trainSplitSave(w);
  };

  gutter.addEventListener('pointerdown', (e) => {
    if (window.matchMedia && !window.matchMedia('(min-width: 1024px)').matches) return;
    e.preventDefault();
    dragging = true;
    startX = e.clientX;
    startW = aside.getBoundingClientRect().width;
    gutter.classList.add('is-dragging');
    document.body.classList.add('train-split-dragging');
    try { gutter.setPointerCapture(e.pointerId); } catch (_) { /* ignore */ }
  });
  gutter.addEventListener('pointermove', (e) => onMove(e.clientX));
  gutter.addEventListener('pointerup', stop);
  gutter.addEventListener('pointercancel', stop);
  gutter.addEventListener('dblclick', () => {
    _trainSplitApply(_TRAIN_SPLIT_DEFAULT);
    _trainSplitSave(_TRAIN_SPLIT_DEFAULT);
  });
}

const _ANN_FILM_KEY = 'edgeai.annotateFilmPx';
const _ANN_RIGHT_KEY = 'edgeai.annotateRightPx';
const _ANN_FILM_DEFAULT = 144;
const _ANN_RIGHT_DEFAULT = 288;
let _annotateSplitBound = false;

function _annotateApplyWidths(filmPx, rightPx) {
  const ws = document.getElementById('annotateWorkspace');
  if (!ws) return;
  if (filmPx != null) ws.style.setProperty('--annotate-film-w', `${Math.round(filmPx)}px`);
  if (rightPx != null) ws.style.setProperty('--annotate-right-w', `${Math.round(rightPx)}px`);
}

function _annotateLoadWidths() {
  let film = _ANN_FILM_DEFAULT;
  let right = _ANN_RIGHT_DEFAULT;
  try {
    const f = parseInt(localStorage.getItem(_ANN_FILM_KEY), 10);
    const r = parseInt(localStorage.getItem(_ANN_RIGHT_KEY), 10);
    if (Number.isFinite(f)) film = f;
    if (Number.isFinite(r)) right = r;
  } catch (_) { /* ignore */ }
  _annotateApplyWidths(film, right);
}

function _bindAnnotateGutter(gutter, panel, {
  cssVar, storageKey, defaultPx, minPx, maxPx, invert,
}) {
  if (!gutter || !panel) return;
  let dragging = false;
  let startX = 0;
  let startW = 0;
  const clamp = (n) => Math.min(maxPx, Math.max(minPx, n));
  const apply = (px) => {
    const ws = document.getElementById('annotateWorkspace');
    if (ws) ws.style.setProperty(cssVar, `${Math.round(px)}px`);
  };
  const save = (px) => {
    try { localStorage.setItem(storageKey, String(Math.round(px))); } catch (_) { /* ignore */ }
  };
  const stop = () => {
    if (!dragging) return;
    dragging = false;
    gutter.classList.remove('is-dragging');
    document.body.classList.remove('annotate-split-dragging');
    const w = panel.getBoundingClientRect().width;
    if (w > 0) save(w);
  };
  gutter.addEventListener('pointerdown', (e) => {
    e.preventDefault();
    e.stopPropagation();
    dragging = true;
    startX = e.clientX;
    startW = panel.getBoundingClientRect().width;
    gutter.classList.add('is-dragging');
    document.body.classList.add('annotate-split-dragging');
    try { gutter.setPointerCapture(e.pointerId); } catch (_) { /* ignore */ }
  });
  gutter.addEventListener('pointermove', (e) => {
    if (!dragging) return;
    const delta = e.clientX - startX;
    const next = clamp(invert ? startW - delta : startW + delta);
    apply(next);
  });
  gutter.addEventListener('pointerup', stop);
  gutter.addEventListener('pointercancel', stop);
  gutter.addEventListener('dblclick', () => {
    apply(defaultPx);
    save(defaultPx);
  });
}

function initAnnotateSplit() {
  if (_annotateSplitBound) {
    _annotateLoadWidths();
    return;
  }
  const film = document.getElementById('filmstripPanel');
  const right = document.getElementById('annotateRightPanel');
  const gFilm = document.getElementById('annotateGutterFilm');
  const gRight = document.getElementById('annotateGutterRight');
  if (!film || !right || !gFilm || !gRight) return;
  _annotateSplitBound = true;
  _annotateLoadWidths();

  // 帧列在左侧：拉右缘加宽；在右侧：拉左缘加宽（invert）
  const filmInvert = () => dockSide === 'right';
  let draggingFilm = false;
  let startX = 0;
  let startW = 0;
  const stopFilm = () => {
    if (!draggingFilm) return;
    draggingFilm = false;
    gFilm.classList.remove('is-dragging');
    document.body.classList.remove('annotate-split-dragging');
    const w = film.getBoundingClientRect().width;
    if (w > 0) {
      try { localStorage.setItem(_ANN_FILM_KEY, String(Math.round(w))); } catch (_) { /* ignore */ }
    }
  };
  gFilm.addEventListener('pointerdown', (e) => {
    e.preventDefault();
    e.stopPropagation();
    draggingFilm = true;
    startX = e.clientX;
    startW = film.getBoundingClientRect().width;
    gFilm.classList.add('is-dragging');
    document.body.classList.add('annotate-split-dragging');
    try { gFilm.setPointerCapture(e.pointerId); } catch (_) { /* ignore */ }
  });
  gFilm.addEventListener('pointermove', (e) => {
    if (!draggingFilm) return;
    const delta = e.clientX - startX;
    const next = Math.min(320, Math.max(96, filmInvert() ? startW - delta : startW + delta));
    _annotateApplyWidths(next, null);
  });
  gFilm.addEventListener('pointerup', stopFilm);
  gFilm.addEventListener('pointercancel', stopFilm);
  gFilm.addEventListener('dblclick', () => {
    _annotateApplyWidths(_ANN_FILM_DEFAULT, null);
    try { localStorage.setItem(_ANN_FILM_KEY, String(_ANN_FILM_DEFAULT)); } catch (_) { /* ignore */ }
  });

  _bindAnnotateGutter(gRight, right, {
    cssVar: '--annotate-right-w',
    storageKey: _ANN_RIGHT_KEY,
    defaultPx: _ANN_RIGHT_DEFAULT,
    minPx: 220,
    maxPx: 480,
    invert: true,
  });
}

function _setTrainChartEmpty(show) {
  const empty = document.getElementById('trainChartEmpty');
  if (empty) empty.classList.toggle('hidden', !show);
}

function resetTrainCurve() {
  trainCurvePts = [];
  const mapEl = document.getElementById('trainMapCurve');
  const lossEl = document.getElementById('trainLossCurve');
  if (mapEl) mapEl.setAttribute('d', '');
  if (lossEl) lossEl.setAttribute('d', '');
  _setTrainChartEmpty(true);
}

function _normMap(v) {
  const n = Number(v);
  if (Number.isNaN(n)) return null;
  return n > 1 ? n / 100 : n; // 兼容 0~1 与百分数
}

function _pointsToPath(pts) {
  if (!pts.length) return '';
  if (pts.length === 1) return `M ${pts[0].x.toFixed(1)} ${pts[0].y.toFixed(1)}`;
  return pts.map((p, i) => `${i ? 'L' : 'M'} ${p.x.toFixed(1)} ${p.y.toFixed(1)}`).join(' ');
}

function _renderTrainCurves() {
  const W = 500, H = 120, padY = 10;
  const totalHint = Math.max(
    1,
    ...trainCurvePts.map(p => p.epoch || 0),
    parseInt((document.getElementById('trainEpochText').textContent || '').split('/').pop(), 10) || 1
  );
  const mapVals = trainCurvePts.map(p => _normMap(p.map50)).filter(v => v != null);
  const lossVals = trainCurvePts.map(p => p.box_loss).filter(v => v != null && !Number.isNaN(Number(v))).map(Number);
  const lossMin = lossVals.length ? Math.min(...lossVals) : 0;
  const lossMax = lossVals.length ? Math.max(...lossVals) : 1;
  const lossSpan = Math.max(1e-6, lossMax - lossMin);

  const mapPts = [];
  const lossPts = [];
  trainCurvePts.forEach(p => {
    const x = ((Math.max(1, p.epoch) - 1) / Math.max(1, totalHint - 1 || 1)) * W;
    const map = _normMap(p.map50);
    if (map != null) {
      // mAP 越高越靠上
      mapPts.push({ x, y: padY + (1 - Math.min(1, Math.max(0, map))) * (H - 2 * padY) });
    }
    if (p.box_loss != null && !Number.isNaN(Number(p.box_loss))) {
      const t = (Number(p.box_loss) - lossMin) / lossSpan;
      // loss 越高越靠上（训练中应逐渐下降）
      lossPts.push({ x, y: padY + (1 - t) * (H - 2 * padY) });
    }
  });
  // 单点时稍拉宽，避免看不见
  if (mapPts.length === 1) mapPts.push({ x: Math.min(W, mapPts[0].x + 8), y: mapPts[0].y });
  if (lossPts.length === 1) lossPts.push({ x: Math.min(W, lossPts[0].x + 8), y: lossPts[0].y });
  document.getElementById('trainMapCurve').setAttribute('d', _pointsToPath(mapPts));
  document.getElementById('trainLossCurve').setAttribute('d', _pointsToPath(lossPts));
  _setTrainChartEmpty(!(mapPts.length || lossPts.length));
}

function _upsertTrainCurve(info) {
  const epoch = Math.max(0, Number(info.epoch) || 0);
  if (epoch <= 0 && info.status === 'starting') {
    resetTrainCurve();
    return;
  }
  if (epoch <= 0) return;
  let pt = trainCurvePts.find(p => p.epoch === epoch);
  if (!pt) {
    pt = { epoch, map50: null, box_loss: null };
    trainCurvePts.push(pt);
    trainCurvePts.sort((a, b) => a.epoch - b.epoch);
  }
  if (info.map50 != null) pt.map50 = Number(info.map50);
  if (info.box_loss != null) pt.box_loss = Number(info.box_loss);
  _renderTrainCurves();
}

let _fixTrainEnvBusy = false;
let _fixTrainEnvWatchdog = null;
let _fixTrainEnvLastProgressAt = 0;
const _FIX_ENV_STALL_UI_MS = 50000;
const _FIX_ENV_STALL_HINT =
  '进度长时间无更新：可点「取消安装」后重试；或关闭应用，在项目目录手动执行：\n'
  + '  .venv\\Scripts\\python.exe -m pip install torch torchvision '
  + '--index-url https://download.pytorch.org/whl/cu128 --default-timeout 1000';

function _clearFixTrainEnvWatchdog() {
  if (_fixTrainEnvWatchdog) {
    clearInterval(_fixTrainEnvWatchdog);
    _fixTrainEnvWatchdog = null;
  }
}

function _setTrainEnvHint(text, { show = true } = {}) {
  const hintEl = document.getElementById('trainInstallHint');
  if (!hintEl) return;
  const t = (text || '').trim();
  if (show && t) {
    hintEl.classList.remove('hidden');
    hintEl.textContent = t;
  } else {
    hintEl.classList.add('hidden');
    hintEl.textContent = '';
  }
}

function _setTrainEnvSlow(text, { show = true } = {}) {
  const slow = document.getElementById('trainSlowReason');
  if (!slow) return;
  const t = (text || '').trim();
  if (show && t) {
    slow.classList.remove('hidden');
    slow.textContent = t;
  } else {
    slow.classList.add('hidden');
    slow.textContent = '';
  }
}

function _armFixTrainEnvWatchdog() {
  _clearFixTrainEnvWatchdog();
  _fixTrainEnvLastProgressAt = Date.now();
  _fixTrainEnvWatchdog = setInterval(() => {
    if (!_fixTrainEnvBusy) {
      _clearFixTrainEnvWatchdog();
      return;
    }
    const silent = Date.now() - _fixTrainEnvLastProgressAt;
    if (silent < _FIX_ENV_STALL_UI_MS) return;
    const secs = Math.floor(silent / 1000);
    _setTrainEnvSlow(
      `安装似乎卡住（已 ${secs}s 未收到进度）。可「取消安装」后重试，或按下方命令手动安装。`
    );
    _setTrainEnvHint(_FIX_ENV_STALL_HINT);
    const label = document.getElementById('trainFixProgressLabel');
    if (label && !String(label.textContent || '').includes('卡住')) {
      label.textContent = `${label.textContent || '安装中'}（界面无新进度）`;
    }
  }, 5000);
}

function refreshGpuEnv() {
  if (location.protocol === 'file:') {
    studioBridge('studio://gpu-status');
    return;
  }
  document.getElementById('trainGpuTitle').textContent = '请在桌面壳中检测显卡';
  document.getElementById('trainGpuDetail').textContent = '浏览器预览无法探测 NVIDIA / CUDA。';
}

function fixTrainEnv() {
  if (_fixTrainEnvBusy) { showToast('正在安装训练环境，请稍候…'); return; }
  if (location.protocol !== 'file:') {
    showToast('请在桌面壳中一键修复环境');
    return;
  }
  studioBridge('studio://fix-train-env');
}

function cancelFixTrainEnv() {
  if (!_fixTrainEnvBusy) return;
  if (location.protocol !== 'file:') return;
  studioBridge('studio://cancel-fix-train-env');
  showToast('已请求取消安装…');
}

function onFixTrainEnvProgress(info) {
  _fixTrainEnvBusy = !!(info && info.busy !== false);
  _fixTrainEnvLastProgressAt = Date.now();
  if (_fixTrainEnvBusy) _armFixTrainEnvWatchdog();
  else _clearFixTrainEnvWatchdog();
  const label = document.getElementById('trainFixProgressLabel');
  const cancelBtn = document.getElementById('cancelFixTrainEnvBtn');
  const pct = Number(info && info.percent);
  const progressState = {
    show: true,
    label: (info && info.message) || '安装中…'
  };
  if (Number.isFinite(pct) && pct >= 0) progressState.percent = Math.min(100, pct);
  else progressState.pctText = '…';
  StudioUI.setProgress(_trainFixProgressRefs, progressState);
  if (label) {
    label.classList.toggle('text-amber-300', !!(info && info.stalled));
    label.classList.toggle('text-slate-400', !(info && info.stalled));
  }
  const fixBtn = StudioUI.setBusy('fixTrainEnvBtn', true, { label: '正在安装…' });
  if (fixBtn) fixBtn.classList.remove('hidden');
  if (cancelBtn) cancelBtn.classList.remove('hidden');
  if (info && info.stalled) {
    _setTrainEnvSlow('下载/安装进度长时间无更新，可取消后重试，或按下方命令手动安装。');
    _setTrainEnvHint((info.hint || '').trim() || _FIX_ENV_STALL_HINT);
  } else if (info && (info.hint || '').trim()) {
    _setTrainEnvHint(String(info.hint).trim());
  } else if (!(info && info.stalled)) {
    // 正常推进时收起卡住提示，避免干扰
    const slow = document.getElementById('trainSlowReason');
    if (slow && /卡住|无新进度|长时间无更新/.test(slow.textContent || '')) {
      _setTrainEnvSlow('', { show: false });
    }
  }
  if (info && info.auto) showToast('检测到训练组件缺失，开始自动安装…');
}

function onFixTrainEnvResult(info) {
  _fixTrainEnvBusy = false;
  _clearFixTrainEnvWatchdog();
  const cancelBtn = document.getElementById('cancelFixTrainEnvBtn');
  const label = document.getElementById('trainFixProgressLabel');
  const ok = !!(info && info.ok);
  const cancelled = !!(info && info.cancelled);
  if (!cancelled) {
    StudioUI.setProgress(_trainFixProgressRefs, { percent: 100 });
  }
  if (label) {
    label.classList.remove('text-amber-300');
    label.classList.add('text-slate-400');
    label.textContent = ok
      ? ((info && info.message) || '安装完成')
      : (cancelled ? '已取消安装' : ((info && info.message) || '安装失败'));
  }
  const fixBtn = StudioUI.setBusy('fixTrainEnvBtn', false, { label: '一键修复环境' });
  if (fixBtn) fixBtn.classList.remove('hidden');
  if (cancelBtn) cancelBtn.classList.add('hidden');
  const msg = (info && info.message) || (ok ? '安装完成' : '安装失败');
  showToast(msg);
  if (ok && info && info.need_restart) {
    showToast('建议重启应用后再开训，以使新模块完全生效');
    _setTrainEnvSlow('安装完成：建议重启应用后再开训。');
    _setTrainEnvHint('', { show: false });
  } else if (cancelled) {
    _setTrainEnvSlow('已取消安装，可稍后点「一键修复环境」重试。');
    _setTrainEnvHint(_FIX_ENV_STALL_HINT);
  } else if (!ok) {
    _setTrainEnvSlow('自动安装失败：可点「一键修复环境」重试，或按下方命令手动安装。');
    _setTrainEnvHint(
      `${msg}\n\n手动安装示例：\n`
      + '  .venv\\Scripts\\python.exe -m pip install torch torchvision '
      + '--index-url https://download.pytorch.org/whl/cu128 --default-timeout 1000'
    );

  } else {
    _setTrainEnvSlow('', { show: false });
    _setTrainEnvHint('', { show: false });
  }
  // 成功才收起进度条；失败/取消保留，方便对照提示重试
  if (ok) {
    setTimeout(() => { if (wrap && !_fixTrainEnvBusy) wrap.classList.add('hidden'); }, 2500);
  }
}

const _TRAIN_CHECK_LABELS = {
  ultralytics: '训练组件',
  torch: '计算库',
  torch_cuda: 'GPU 加速库',
  nvidia_driver: '显卡驱动',
  gpu_cuda: '显卡可用',
};

function _trainCheckLabel(c) {
  return _TRAIN_CHECK_LABELS[c && c.id] || c.label || c.id || '组件';
}

function _renderTrainEnvChip(c) {
  const tip = String((c && (c.tip || c.detail)) || '').replace(/"/g, '&quot;');
  const ok = !!(c && c.ok);
  return `<span class="train-env-chip ${ok ? 'ok' : 'bad'}" title="${tip}">${ok ? '✓' : '✗'} ${_trainCheckLabel(c)}</span>`;
}

function onGpuEnv(info) {
  if (!info) return;
  trainGpuEnv = info;
  const banner = document.getElementById('trainGpuBanner');
  const title = document.getElementById('trainGpuTitle');
  const detail = document.getElementById('trainGpuDetail');
  const meta = document.getElementById('trainGpuMeta');
  const slow = document.getElementById('trainSlowReason');
  const checksEl = document.getElementById('trainEnvChecks');
  const hintEl = document.getElementById('trainInstallHint');
  const fixBtn = document.getElementById('fixTrainEnvBtn');
  const envDot = document.getElementById('trainEnvStatusDot');
  const techWrap = document.getElementById('trainEnvTechDetails');
  const techBody = document.getElementById('trainEnvTechBody');
  const checks = Array.isArray(info.checks) ? info.checks : [];
  const gpuName = (info.gpu_name || info.train_device || '').trim();

  // 标题偏产品话：就绪只说「就绪」，失败说清能否开训
  if (info.status === 'ok') {
    title.textContent = '训练环境就绪';
    detail.textContent = '本机可进行 GPU 训练，可直接启动任务';
  } else if (info.status === 'warn') {
    title.textContent = info.title || '环境可用，但有注意项';
    detail.textContent = info.detail || '仍可尝试训练，建议先确认显卡与驱动。';
  } else {
    title.textContent = info.title || '训练环境未就绪';
    detail.textContent = info.detail || '当前无法 GPU 训练，请先修复环境。';
  }

  // 主行：就绪展示显卡名；异常只展示缺失项，避免术语墙
  if (meta) {
    if ((info.status === 'ok' || info.status === 'warn') && gpuName
        && !/不可用|CPU/.test(gpuName)) {
      meta.textContent = gpuName;
      meta.classList.remove('hidden');
    } else {
      meta.textContent = '';
      meta.classList.add('hidden');
    }
  }
  if (checksEl) {
    if (info.status === 'ok' || info.status === 'warn') {
      checksEl.classList.add('hidden');
      checksEl.innerHTML = '';
    } else {
      const bad = checks.filter(c => !c.ok);
      if (!bad.length) {
        checksEl.classList.add('hidden');
        checksEl.innerHTML = '';
      } else {
        checksEl.classList.remove('hidden');
        checksEl.innerHTML = bad.map(c => _renderTrainEnvChip({
          ...c,
          tip: c.detail || '',
        })).join('');
      }
    }
  }
  // 技术明细折叠：驱动 / 算力 / Torch 版本等
  if (techWrap && techBody) {
    const techChips = [
      ...checks.map(c => ({
        ok: !!c.ok,
        id: c.id,
        label: c.label,
        tip: `${_trainCheckLabel(c)}：${c.detail || (c.ok ? '正常' : '缺失')}`,
      })),
      info.driver_version && info.driver_version !== '未知'
        ? { ok: true, label: `驱动 ${info.driver_version}`, tip: 'NVIDIA 驱动版本' }
        : null,
      info.compute_capability && info.compute_capability !== '—'
        ? { ok: true, label: `算力 ${info.compute_capability}`, tip: 'GPU Compute Capability' }
        : null,
      info.torch_cuda
        ? { ok: true, label: String(info.torch_cuda), tip: 'PyTorch / CUDA 运行时' }
        : null,
    ].filter(Boolean);
    if (techChips.length) {
      techWrap.classList.remove('hidden');
      techBody.innerHTML = techChips.map(c => {
        const tip = String(c.tip || '').replace(/"/g, '&quot;');
        const ok = c.ok !== false;
        const label = c.id ? _trainCheckLabel(c) : c.label;
        return `<span class="train-env-chip ${ok ? 'ok' : 'bad'}" title="${tip}">${ok ? '✓' : '✗'} ${label}</span>`;
      }).join('');
    } else {
      techWrap.classList.add('hidden');
      techBody.innerHTML = '';
    }
  }

  const softMissing = checks.some(c => !c.ok && ['ultralytics', 'torch', 'torch_cuda'].includes(c.id));
  if (fixBtn) {
    if (info.status === 'unsupported' && softMissing && !_fixTrainEnvBusy) {
      fixBtn.classList.remove('hidden');
    } else if (!_fixTrainEnvBusy && info.status !== 'unsupported') {
      fixBtn.classList.add('hidden');
    }
  }
  if (hintEl && !_fixTrainEnvBusy) {
    const hint = (info.install_hint || '').trim();
    if (hint && info.status === 'unsupported') {
      hintEl.classList.remove('hidden');
      hintEl.textContent = hint + '\n\n也可点「一键修复环境」自动安装。';
    } else if (!(hintEl.textContent || '').includes('自动安装失败')) {
      if (!hint || info.status !== 'unsupported') {
        hintEl.classList.add('hidden');
        hintEl.textContent = '';
      }
    }
  }

  banner.classList.remove('border-emerald-500/40', 'border-amber-500/40', 'border-rose-500/40', 'bg-emerald-500/5', 'bg-amber-500/5', 'bg-rose-500/5');
  if (envDot) envDot.className = 'w-1.5 h-1.5 rounded-full shrink-0';
  if (info.status === 'ok') {
    banner.classList.add('border-emerald-500/40', 'bg-emerald-500/5');
    if (envDot) envDot.classList.add('bg-emerald-400');
    if (!_fixTrainEnvBusy) {
      slow.classList.add('hidden');
      slow.textContent = '';
    }
  } else if (info.status === 'warn') {
    banner.classList.add('border-amber-500/40', 'bg-amber-500/5');
    if (envDot) envDot.classList.add('bg-amber-400');
    slow.classList.remove('hidden');
    slow.textContent = '仍可尝试训练，但不在官方推荐范围内。';
  } else {
    banner.classList.add('border-rose-500/40', 'bg-rose-500/5');
    if (envDot) envDot.classList.add('bg-rose-400');
    if (!_fixTrainEnvBusy) {
      slow.classList.remove('hidden');
      slow.textContent = '无法开训：可点「一键修复环境」，或按下方命令手动安装。';
    } else if (!(slow.textContent || '').includes('卡住')) {
      slow.classList.remove('hidden');
      slow.textContent = '正在安装缺失组件，请稍候…';
    }
  }
  if (!_trainBusy) {
    _syncTrainBtnEnabled();
  }
}

function _syncTrainBtnEnabled() {
  const btn = document.getElementById('trainBtn');
  if (!btn) return;
  // 训练中才硬禁用；环境未就绪时仍可点，由 startTraining 给出明确提示
  const hardBlock = !!_trainBusy;
  const softBlock = !_trainBusy && (
    (trainGpuEnv && trainGpuEnv.status === 'unsupported') || !!_fixTrainEnvBusy
  );
  StudioUI.setBusy(btn, hardBlock, { dim: softBlock });
  btn.title = hardBlock
    ? '训练进行中'
    : (_fixTrainEnvBusy
      ? '正在安装训练环境'
      : (trainGpuEnv && trainGpuEnv.status === 'unsupported'
        ? '训练环境未就绪，点击查看提示'
        : '启动训练'));
}

function _showSlowReason(text) {
  const slow = document.getElementById('trainSlowReason');
  if (!text) return;
  slow.classList.remove('hidden');
  slow.textContent = text;
}

function _flashTrainDatasetNeed() {
  const pathEl = document.getElementById('trainDatasetPath');
  if (!pathEl) return;
  pathEl.classList.add('border-amber-400', 'ring-2', 'ring-amber-400/30');
  setTimeout(() => {
    pathEl.classList.remove('border-amber-400', 'ring-2', 'ring-amber-400/30');
  }, 2200);
}

function pickTrainDataset() {
  if (location.protocol === 'file:') {
    studioBridge('studio://pick-train-dataset');
    return;
  }
  showToast('请在桌面壳（edgeai-studio）中选择 data.yaml');
}

function onTrainDatasetPicked(info) {
  if (!info || !info.data_yaml) return;
  trainDataset = info;
  const pathEl = document.getElementById('trainDatasetPath');
  const metaEl = document.getElementById('trainDatasetMeta');
  pathEl.textContent = info.data_yaml;
  pathEl.title = info.data_yaml;
  pathEl.classList.remove('text-slate-500');
  pathEl.classList.add('text-slate-200');
  const classes = (info.class_names || []).join(', ') || '—';
  const nImg = info.image_count != null ? info.image_count : '—';
  const nLab = info.label_count != null ? info.label_count : '—';
  metaEl.innerHTML =
    `<span class="inline-flex items-center gap-1.5 text-emerald-400">`
    + `<span class="w-1.5 h-1.5 rounded-full bg-emerald-400 inline-block"></span>`
    + `${info.display_name || '数据集'} · 图 ${nImg} / 标注 ${nLab}</span>`
    + `<span class="text-slate-500"> · 类别 [${classes}]</span>`;
  metaEl.className = 'text-[11px] mt-2 leading-relaxed';
  showToast(`已选择数据集：${info.display_name}`);
}

function _num(id, fallback) {
  const el = document.getElementById(id);
  const v = el ? parseFloat(el.value) : NaN;
  return Number.isFinite(v) ? v : fallback;
}
function _int(id, fallback) {
  const el = document.getElementById(id);
  const v = el ? parseInt(el.value, 10) : NaN;
  return Number.isFinite(v) ? v : fallback;
}
function _checked(id, fallback) {
  const el = document.getElementById(id);
  return el ? !!el.checked : !!fallback;
}

function syncTrainOptimizerUI() {
  const opt = (document.getElementById('trainOptimizer') || {}).value || 'auto';
  const auto = opt === 'auto';
  ['trainLr0', 'trainMomentum'].forEach(id => {
    const el = document.getElementById(id);
    if (!el) return;
    el.disabled = auto;
    el.classList.toggle('opacity-50', auto);
    el.classList.toggle('cursor-not-allowed', auto);
  });
}

function getTrainRequest() {
  if (!trainDataset || !trainDataset.data_yaml) return null;
  const epochs = Math.max(1, _int('trainEpochs', 1));
  const imgsz = Math.max(32, _int('trainImgsz', 640));
  const optimizer = (document.getElementById('trainOptimizer') || {}).value || 'auto';
  const closeMosaicRaw = _int('trainCloseMosaic', 10);
  return {
    data_yaml: trainDataset.data_yaml,
    display_name: trainDataset.display_name || '',
    epochs,
    batch: Math.max(1, _int('trainBatch', 16)),
    imgsz,
    device: String((document.getElementById('trainDevice') || {}).value || '0').trim() || '0',
    seed: Math.max(0, _int('trainSeed', 42)),
    workers: Math.max(0, _int('trainWorkers', 0)),
    pretrained: (document.getElementById('trainPretrained') || {}).value || 'yolov8n.pt',
    optimizer,
    lr0: _num('trainLr0', 0.001),
    lrf: _num('trainLrf', 0.01),
    momentum: _num('trainMomentum', 0.937),
    weight_decay: _num('trainWeightDecay', 0.0005),
    cos_lr: _checked('trainCosLr', false),
    warmup_epochs: Math.max(0, _num('trainWarmupEpochs', 3)),
    amp: _checked('trainAmp', true),
    deterministic: _checked('trainDeterministic', true),
    box: _num('trainBox', 7.5),
    cls: _num('trainCls', 0.5),
    dfl: _num('trainDfl', 1.5),
    hsv_h: _num('trainHsvH', 0.015),
    hsv_s: _num('trainHsvS', 0.7),
    hsv_v: _num('trainHsvV', 0.4),
    degrees: _num('trainDegrees', 0),
    translate: _num('trainTranslate', 0.1),
    scale: _num('trainScale', 0.5),
    flipud: _num('trainFlipud', 0),
    fliplr: _num('trainFliplr', 0.5),
    mosaic: _num('trainMosaic', 1),
    mixup: _num('trainMixup', 0),
    close_mosaic: Math.max(0, Math.min(epochs, closeMosaicRaw)),
    export_onnx: true
  };
}
syncTrainOptimizerUI();

function _fmtPct(v) {
  if (v == null || Number.isNaN(Number(v))) return '—';
  return `${(Number(v) * (Number(v) <= 1 ? 100 : 1)).toFixed(1)}%`;
}
function _fmtLoss(v) {
  if (v == null || Number.isNaN(Number(v))) return '—';
  return Number(v).toFixed(3);
}
function _fmtElapsed(sec) {
  const s = Math.max(0, Math.round(Number(sec) || 0));
  const mm = String(Math.floor(s / 60)).padStart(2, '0');
  const ss = String(s % 60).padStart(2, '0');
  return `${mm}m ${ss}s`;
}
function _setTrainBusy(busy) {
  _trainBusy = !!busy;
  _syncTrainBtnEnabled();
}

let _trainStartForceArmed = false;
let _trainStartWatchdog = null;
let _trainPrepTimer = null;
let _trainPrepStartedAt = 0;
let _trainPrepPhase = '';
let _trainPrepName = '';
let _trainPrepTotal = 0;
let _trainPrepDevice = '';
let _trainHasEpoch = false;

function _clearTrainStartWatchdog() {
  if (_trainStartWatchdog) {
    clearTimeout(_trainStartWatchdog);
    _trainStartWatchdog = null;
  }
}

function _stopTrainPrepHeartbeat() {
  if (_trainPrepTimer) {
    clearInterval(_trainPrepTimer);
    _trainPrepTimer = null;
  }
}

function _setTrainIndeterminate(on) {
  const bar = document.getElementById('trainProgressBar');
  if (!bar) return;
  bar.classList.toggle('train-progress-indeterminate', !!on);
  if (on && (!bar.style.width || bar.style.width === '0%')) bar.style.width = '38%';
}

function _updateTrainChartEmpty(title, hint) {
  const t = document.getElementById('trainChartEmptyTitle');
  const h = document.getElementById('trainChartEmptyHint');
  if (t && title) t.textContent = title;
  if (h && hint) h.textContent = hint;
}

function _trainPrepHintByElapsed(sec) {
  if (sec < 8) return '正在校验参数并启动训练进程…';
  if (sec < 20) return '可能正在加载 ultralytics / PyTorch，首次会稍慢…';
  if (sec < 45) return '可能正在准备权重、缓存数据集或预热 CUDA…';
  if (sec < 90) return '仍在初始化训练循环；大图集或首次 CUDA 编译会更久…';
  return '启动超过 90 秒仍无 epoch：可再点「启动训练」强制重试，或查看控制台日志。';
}

function _paintTrainPrepUi() {
  if (!_trainBusy || _trainHasEpoch) return;
  const sec = Math.max(0, Math.round((Date.now() - _trainPrepStartedAt) / 1000));
  const name = _trainPrepName || 'train';
  const phase = _trainPrepPhase || '正在启动训练…';
  const text = document.getElementById('trainStatusText');
  const epochEl = document.getElementById('trainEpochText');
  const hw = document.getElementById('trainHwInfo');
  if (text) text.textContent = phase;
  if (epochEl) {
    epochEl.textContent = _trainPrepTotal
      ? `准备中 · 共 ${_trainPrepTotal} epoch`
      : '准备中…';
  }
  if (hw) {
    const dev = _trainPrepDevice || '设备检测中';
    hw.textContent = `${dev} · 耗时 ${_fmtElapsed(sec)}`;
  }
  _updateTrainChartEmpty('训练准备中，曲线稍后出现', phase);
  const hint = _trainPrepHintByElapsed(sec);
  // 后端已有更具体文案时，心跳只补耗时提示，不覆盖下载/加载细节
  const slow = document.getElementById('trainSlowReason');
  const keepBackend = slow && !slow.classList.contains('hidden') && /下载|权重|缓存|镜像|加载|初始化|预热|扫描|校验/.test(slow.textContent || '');
  if (!keepBackend) _showSlowReason(`${hint}（任务 ${name}）`);
  else if (sec >= 8 && !(slow.textContent || '').includes('已等待')) {
    _showSlowReason(`${slow.textContent} · 已等待 ${_fmtElapsed(sec)}`);
  }
}

function _startTrainPrepHeartbeat(name) {
  _stopTrainPrepHeartbeat();
  _trainPrepStartedAt = Date.now();
  _trainPrepName = name || '';
  _trainHasEpoch = false;
  _trainPrepTimer = setInterval(_paintTrainPrepUi, 1000);
  _paintTrainPrepUi();
}

function _markTrainStartingUi(name) {
  const dot = document.getElementById('trainStatusDot');
  const text = document.getElementById('trainStatusText');
  const epochs = Number(document.getElementById('trainEpochs')?.value) || 0;
  _trainPrepPhase = name ? `正在启动 · ${name}` : '正在启动训练…';
  _trainPrepTotal = epochs;
  _trainPrepDevice = (trainGpuEnv && (trainGpuEnv.train_device || trainGpuEnv.gpu_name)) || '';
  if (dot) dot.className = 'w-2.5 h-2.5 rounded-full bg-amber-400 animate-pulse shrink-0 ring-4 ring-amber-400/20';
  if (text) text.textContent = _trainPrepPhase;
  document.getElementById('trainEpochText').textContent = epochs ? `准备中 · 共 ${epochs} epoch` : '准备中…';
  document.getElementById('trainHwInfo').textContent = `${_trainPrepDevice || '设备检测中'} · 耗时 00m 00s`;
  _setTrainIndeterminate(true);
  _setTrainChartEmpty(true);
  _updateTrainChartEmpty('训练准备中，曲线稍后出现', '正在校验参数并启动后台进程…');
  document.getElementById('trainArtifactCard').classList.add('opacity-50');
  _showSlowReason('已发送启动请求，正在准备训练环境…');
  _startTrainPrepHeartbeat(name);
}

function startTraining() {
  if (_trainBusy && !_trainStartForceArmed) {
    _trainStartForceArmed = true;
    showToast('若长时间无进度，请再点一次强制重试');
    setTimeout(() => { _trainStartForceArmed = false; }, 4000);
    return;
  }
  if (_trainBusy && _trainStartForceArmed) {
    // 强制解除前端卡住态，并通知壳终止旧任务后重开
    _trainBusy = false;
    _exportingYolo = false;
    _pendingStartTrainAfterExport = false;
    _trainStartForceArmed = false;
    _clearTrainStartWatchdog();
    _stopTrainPrepHeartbeat();
    _setTrainIndeterminate(false);
    showToast('正在强制重新启动训练…');
  }
  if (_fixTrainEnvBusy) {
    showToast('正在安装训练环境，请稍候完成后再开训');
    return;
  }
  if (_exportingYolo) {
    showToast('正在从标注生成训练数据，请稍候…');
    return;
  }
  if (!trainDataset || !trainDataset.data_yaml) {
    // 标注完成后可直接开训：自动导出 YOLO 并绑定
    const ready = countTrainableFrames();
    if (ready.list.length && location.protocol === 'file:') {
      _pendingStartTrainAfterExport = true;
      _exportScopeOverride = ready.scope;
      _exportingYolo = true;
      if (ready.note) showToast(ready.note);
      else showToast(`正在从当前标注生成训练数据（${ready.list.length} 张）…`);
      _showSlowReason('标注完成后可直接开训：正在打包 YOLO 工程并自动启动…');
      studioBridge('studio://export-yolo');
      return;
    }
    showToast('请先在标注页完成标注，或选择已有 data.yaml');
    _flashTrainDatasetNeed();
    _showSlowReason('未找到可训练样本：请先导入并标注图像（矩形/多边形），或点「浏览」选择已有 YOLO 工程。');
    pickTrainDataset();
    return;
  }
  if (trainGpuEnv && trainGpuEnv.status === 'unsupported') {
    const why = trainGpuEnv.detail || '当前无法使用 GPU';
    _showSlowReason('已禁止开训（仅支持 GPU）：' + why);
    showToast('训练环境未就绪，无法开训');
    return;
  }
  if (trainGpuEnv && trainGpuEnv.status === 'warn') {
    _showSlowReason(trainGpuEnv.detail || '');
  }
  if (location.protocol === 'file:') {
    const name = trainDataset.display_name || '';
    showToast('正在启动训练…');
    _markTrainStartingUi(name);
    _setTrainBusy(true);
    _clearTrainStartWatchdog();
    _trainStartWatchdog = setTimeout(() => {
      if (!_trainBusy || _trainHasEpoch) return;
      _showSlowReason(_trainPrepHintByElapsed(90));
      showToast('训练启动较慢，仍在准备中…');
    }, 90000);
    studioBridge('studio://start-train');
    return;
  }
  showToast('请在桌面壳（edgeai-studio）中启动训练');
}

function onTrainProgress(info) {
  if (!info) return;
  _trainStartForceArmed = false;
  _setTrainBusy(true);
  if (!_trainPrepStartedAt) _trainPrepStartedAt = Date.now();
  if (!_trainPrepTimer && info.status === 'starting') {
    _startTrainPrepHeartbeat(info.display_name || info.run_name || '');
  }
  const name = info.display_name || info.run_name || 'train';
  const total = Math.max(1, Number(info.total) || 1);
  const epoch = Math.max(0, Number(info.epoch) || 0);
  const starting = info.status === 'starting' || (!epoch && info.status !== 'running');
  if (info.display_name || info.run_name) _trainPrepName = name;
  if (total) _trainPrepTotal = total;
  if (info.device) _trainPrepDevice = info.device;
  if (info.slow_reason) _trainPrepPhase = info.slow_reason;
  else if (starting) _trainPrepPhase = `准备训练 · ${name}`;
  else _trainPrepPhase = `训练进行中 · ${name}`;

  if (starting) {
    resetTrainCurve();
    _setTrainChartEmpty(true);
    _setTrainIndeterminate(true);
    _updateTrainChartEmpty('训练准备中，曲线稍后出现', _trainPrepPhase);
  } else {
    _trainHasEpoch = true;
    _clearTrainStartWatchdog();
    _stopTrainPrepHeartbeat();
    _setTrainIndeterminate(false);
  }

  const pct = starting ? 12 : Math.min(100, Math.round((epoch / total) * 100));
  document.getElementById('trainStatusDot').className = 'w-2.5 h-2.5 rounded-full bg-amber-400 animate-pulse shrink-0 ring-4 ring-amber-400/20';
  document.getElementById('trainStatusText').textContent = _trainPrepPhase;
  if (!starting) StudioUI.setProgress(_trainProgressRefs, { percent: pct });
  document.getElementById('trainEpochText').textContent = starting
    ? `准备中 · 共 ${total} epoch`
    : `Epoch ${epoch} / ${total}`;
  if (info.map50 != null) document.getElementById('metricMap').textContent = _fmtPct(info.map50);
  if (info.box_loss != null) document.getElementById('metricLoss').textContent = _fmtLoss(info.box_loss);
  if (info.recall != null) document.getElementById('metricRecall').textContent = _fmtPct(info.recall);
  const elapsed = (info.elapsed_sec != null && info.elapsed_sec !== '')
    ? Number(info.elapsed_sec)
    : Math.max(0, (Date.now() - _trainPrepStartedAt) / 1000);
  const dev = info.device || _trainPrepDevice || '…';
  document.getElementById('trainHwInfo').textContent = `${dev} · 耗时 ${_fmtElapsed(elapsed)}`;
  if (info.slow_reason) _showSlowReason(info.slow_reason);
  if (!starting) _upsertTrainCurve(info);
  document.getElementById('trainArtifactCard').classList.add('opacity-50');
}

function onTrainFinished(info) {
  _clearTrainStartWatchdog();
  _stopTrainPrepHeartbeat();
  _setTrainIndeterminate(false);
  _trainHasEpoch = true;
  _trainStartForceArmed = false;
  _setTrainBusy(false);
  trainLastArtifact = info || null;
  const name = (info && (info.display_name || info.run_name)) || 'train';
  const total = (info && info.total) || 1;
  document.getElementById('trainStatusDot').className = 'w-2.5 h-2.5 rounded-full bg-emerald-400 shrink-0 ring-4 ring-emerald-400/20';
  document.getElementById('trainStatusText').textContent = `训练已完成 · ${name}`;
  StudioUI.setProgress(_trainProgressRefs, { percent: 100 });
  document.getElementById('trainEpochText').textContent = `Epoch ${total} / ${total}`;
  if (info) {
    if (info.map50 != null) document.getElementById('metricMap').textContent = _fmtPct(info.map50);
    if (info.box_loss != null) document.getElementById('metricLoss').textContent = _fmtLoss(info.box_loss);
    if (info.recall != null) document.getElementById('metricRecall').textContent = _fmtPct(info.recall);
    document.getElementById('trainHwInfo').textContent =
      `${info.device || '设备'} · 耗时 ${_fmtElapsed(info.elapsed_sec)}`;
    if (info.slow_reason) _showSlowReason(info.slow_reason);
    _upsertTrainCurve(info);
    const parts = [];
    if (info.best_pt) parts.push(`best.pt → ${info.best_pt}`);
    if (info.onnx) parts.push(`onnx → ${info.onnx}`);
    document.getElementById('trainArtifactTitle').textContent = '已生成训练权重';
    document.getElementById('trainArtifactMeta').textContent = parts.join(' · ') || (info.save_dir || '');
    document.getElementById('trainArtifactMeta').title = document.getElementById('trainArtifactMeta').textContent;
  }
  document.getElementById('trainArtifactCard').classList.remove('opacity-50');
  syncDeployArtifactUI();
  showToast(`训练完成：${name}`);
}

function onTrainFailed(info) {
  _clearTrainStartWatchdog();
  _stopTrainPrepHeartbeat();
  _setTrainIndeterminate(false);
  _trainStartForceArmed = false;
  _setTrainBusy(false);
  const msg = (info && info.message) || '训练失败';
  document.getElementById('trainStatusDot').className = 'w-2.5 h-2.5 rounded-full bg-rose-500 shrink-0 ring-4 ring-rose-500/20';
  document.getElementById('trainStatusText').textContent = '训练失败';
  document.getElementById('trainArtifactCard').classList.add('opacity-50');
  _updateTrainChartEmpty('训练未完成', msg);
  _showSlowReason(msg);
  const banner = document.getElementById('trainGpuBanner');
  if (banner) {
    banner.classList.remove('border-emerald-500/40', 'border-amber-500/40', 'bg-emerald-500/5', 'bg-amber-500/5');
    banner.classList.add('border-rose-500/40', 'bg-rose-500/5');
  }
  showToast(msg);
}

function openTrainArtifactDir() {
  const dir = trainLastArtifact && trainLastArtifact.save_dir;
  if (!dir) return showToast('尚无训练产物目录');
  // 不要把 Windows 路径塞进 studio://?path=（WebEngine 易崩）；目录由壳缓存
  if (location.protocol === 'file:') {
    studioBridge('studio://open-train-dir');
    return;
  }
  showToast(dir);
}
