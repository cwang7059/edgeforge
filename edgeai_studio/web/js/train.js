/** EdgeAI Studio — 训练页：数据集、开训与进度 */
let _trainBusy = false;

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
