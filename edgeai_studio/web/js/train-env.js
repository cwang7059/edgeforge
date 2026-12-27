/** EdgeAI Studio — 训练页：GPU 环境与一键修复 */
let _fixTrainEnvBusy = false;
let _fixTrainEnvWatchdog = null;
let _fixTrainEnvLastProgressAt = 0;
let _gpuEnvLoading = false;
let _gpuEnvLoadedAt = 0;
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

function refreshGpuEnv(opts) {
  const ifNeeded = !!(opts && opts.ifNeeded);
  if (ifNeeded && (trainGpuEnv || _gpuEnvLoading)) return;
  if (location.protocol === 'file:') {
    _gpuEnvLoading = true;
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
  _gpuEnvLoading = false;
  _gpuEnvLoadedAt = Date.now();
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
