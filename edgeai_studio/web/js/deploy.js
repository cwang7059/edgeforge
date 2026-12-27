/** EdgeAI Studio — 部署页：设备、SSH 下发 */
function appendEdgeLog(html) {
  const box = document.getElementById('edgeLogs');
  if (!box) return;
  const now = new Date();
  const ts = [now.getHours(), now.getMinutes(), now.getSeconds()].map(n => String(n).padStart(2, '0')).join(':');
  const row = document.createElement('div');
  row.innerHTML = `<span class="text-slate-500">[${ts}]</span> ${html}`;
  box.appendChild(row);
  box.scrollTop = box.scrollHeight;
}
function clearEdgeLogs() {
  const box = document.getElementById('edgeLogs');
  if (!box) return;
  box.innerHTML = '<div><span class="text-slate-500">[系统]</span> 日志已清空。</div>';
}
function _newDeviceId() {
  return 'dev-' + Date.now().toString(36) + '-' + Math.random().toString(36).slice(2, 7);
}
function openAddDeviceModal(editId) {
  const title = document.getElementById('deviceModalTitle');
  const idEl = document.getElementById('editDeviceId');
  const d = editId ? devices.find(x => x.id === editId) : null;
  idEl.value = d ? d.id : '';
  title.textContent = d ? '编辑端侧设备' : '接入端侧网关';
  document.getElementById('newDevName').value = d ? (d.name || '') : '';
  document.getElementById('newDevHost').value = d ? (d.host || '') : '';
  document.getElementById('newDevPort').value = d ? (d.port || 22) : 22;
  document.getElementById('newDevUser').value = d ? (d.username || 'root') : 'root';
  document.getElementById('newDevPass').value = d ? (d.password || '') : '';
  document.getElementById('newDevRemote').value = d ? (d.remote_dir || '/userdata/models') : '/userdata/models';
  document.getElementById('addDeviceModal').classList.remove('hidden');
}
let _devicesLoaded = false;
let _devicesLoading = false;
function loadDevicesFromShell(opts) {
  const ifNeeded = !!(opts && opts.ifNeeded);
  if (ifNeeded && (_devicesLoaded || _devicesLoading)) return;
  if (location.protocol === 'file:') {
    _devicesLoading = true;
    studioBridge('studio://devices-load');
  }
}
function onDevicesLoaded(info) {
  _devicesLoaded = true;
  _devicesLoading = false;
  const list = (info && info.devices) || [];
  devices = Array.isArray(list) ? list.map(d => ({
    id: d.id || _newDeviceId(),
    name: d.name || d.host || 'device',
    host: d.host || '',
    port: d.port || 22,
    username: d.username || 'root',
    password: d.password || '',
    remote_dir: d.remote_dir || '/userdata/models',
    selected: d.selected !== false,
    online: d.online,
    model: d.model || '待下发',
    last_error: d.last_error || ''
  })) : [];
  renderDevices();
}
function getDevicesPayload() {
  return { devices: devices.slice() };
}
function saveDevices() {
  if (location.protocol !== 'file:') return showToast('请在桌面壳中保存设备');
  studioBridge('studio://devices-save');
}
function onDevicesSaved(info) {
  if (!info) return;
  showToast(info.message || (info.ok ? '已保存' : '保存失败'));
  if (info.ok && Array.isArray(info.devices)) onDevicesLoaded(info);
}
function getProbeDevicePayload() {
  const d = devices.find(x => x.id === _probeDeviceId);
  return d || null;
}
function probeDevice(id) {
  _probeDeviceId = id;
  if (location.protocol !== 'file:') return showToast('请在桌面壳中测试连接');
  appendEdgeLog(`<span class="text-blue-400">[系统]</span> 正在探测设备连接…`);
  studioBridge('studio://device-probe');
}
function onDeviceProbeResult(info) {
  if (!info) return;
  const id = info.id || _probeDeviceId;
  const d = devices.find(x => x.id === id);
  if (d) {
    d.online = !!info.online;
    d.last_error = info.ok ? '' : (info.message || '');
  }
  renderDevices();
  appendEdgeLog(
    info.ok
      ? `<span class="text-emerald-400">[连通]</span> ${info.message || 'OK'}`
      : `<span class="text-rose-400">[失败]</span> ${info.message || '无法连接'}`
  );
  showToast(info.message || (info.ok ? '连通' : '连接失败'));
}
function removeDevice(id) {
  devices = devices.filter(d => d.id !== id);
  renderDevices();
  saveDevices();
}
function renderDevices() {
  const grid = document.getElementById('devicesGrid');
  const countEl = document.getElementById('deployDeviceCount');
  if (countEl) {
    const sel = devices.filter(d => d.selected).length;
    countEl.textContent = devices.length
      ? (sel ? `${devices.length} 台 · 已选 ${sel}` : `${devices.length} 台`)
      : '0 台';
  }
  if (!grid) return;
  if (!devices.length) {
    grid.innerHTML = `
      <div class="col-span-full flex flex-col items-center justify-center text-center py-12 px-6">
        <div class="w-12 h-12 rounded-2xl border border-slate-700/80 bg-slate-900/50 flex items-center justify-center mb-3">
          <svg class="w-5 h-5 text-slate-500" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true">
            <rect x="3" y="6" width="18" height="12" rx="2"/><path stroke-linecap="round" d="M7 18v2m10-2v2M12 10v2"/>
          </svg>
        </div>
        <div class="text-[13px] text-slate-300 font-medium">暂无端侧设备</div>
        <div class="text-[11px] text-slate-500 mt-1 max-w-xs leading-relaxed">添加网关或边缘节点的 SSH 信息后，即可测试连接并一键下发</div>
        <button type="button" onclick="openAddDeviceModal()" class="mt-4 text-[12px] px-3.5 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-500 text-white font-medium transition">＋ 添加设备</button>
      </div>`;
    return;
  }
  grid.innerHTML = devices.map((d, i) => {
    const online = d.online === true;
    const unknown = d.online == null;
    const border = d.selected
      ? 'border-blue-500/50 ring-1 ring-blue-500/20 bg-blue-500/[0.04]'
      : 'border-slate-800 hover:border-slate-700';
    const status = online
      ? '<span class="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-emerald-500/15 text-emerald-400 text-[10px] font-medium"><span class="w-1.5 h-1.5 rounded-full bg-emerald-400"></span>在线</span>'
      : unknown
        ? '<span class="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-slate-800 text-slate-400 text-[10px]"><span class="w-1.5 h-1.5 rounded-full bg-slate-500"></span>未探测</span>'
        : '<span class="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-rose-500/15 text-rose-300 text-[10px] font-medium"><span class="w-1.5 h-1.5 rounded-full bg-rose-400"></span>离线</span>';
    const err = d.last_error
      ? `<div class="text-[10px] text-rose-300/90 truncate pt-0.5" title="${String(d.last_error).replace(/"/g,'&quot;')}">${d.last_error}</div>`
      : '';
    return `
    <div class="theme-panel bg-[#0f1520] border ${border} rounded-xl p-3.5 space-y-3 transition">
      <div class="flex items-center justify-between gap-2">
        <label class="flex items-center gap-2.5 font-medium text-[13px] text-slate-100 min-w-0 cursor-pointer">
          <input type="checkbox" ${d.selected ? 'checked' : ''}
            onchange="devices[${i}].selected=this.checked; renderDevices();"
            class="rounded bg-slate-800 border-slate-600 text-blue-500 focus:ring-blue-500/40">
          <span class="truncate">${d.name || d.host}</span>
        </label>
        ${status}
      </div>
      <div class="rounded-lg bg-[#0B0F17]/80 border border-slate-800/80 px-2.5 py-2 space-y-1.5 text-[11px]">
        <div class="flex justify-between gap-2"><span class="text-slate-500 shrink-0">SSH</span><span class="font-mono text-slate-200 truncate">${d.username || 'root'}@${d.host || '—'}:${d.port || 22}</span></div>
        <div class="flex justify-between gap-2"><span class="text-slate-500 shrink-0">远端</span><span class="font-mono text-slate-300 truncate">${d.remote_dir || '/userdata/models'}</span></div>
        <div class="flex justify-between gap-2"><span class="text-slate-500 shrink-0">模型</span><span class="font-mono text-slate-200 truncate">${d.model || '待下发'}</span></div>
        ${err}
      </div>
      <div class="flex flex-wrap gap-1.5">
        <button type="button" onclick="probeDevice('${d.id}')" class="px-2.5 py-1 rounded-lg text-[10px] bg-slate-800/90 border border-slate-700 text-slate-300 hover:bg-slate-700 transition">测试连接</button>
        <button type="button" onclick="openAddDeviceModal('${d.id}')" class="px-2.5 py-1 rounded-lg text-[10px] bg-slate-800/90 border border-slate-700 text-slate-300 hover:bg-slate-700 transition">编辑</button>
        <button type="button" onclick="removeDevice('${d.id}')" class="px-2.5 py-1 rounded-lg text-[10px] bg-rose-500/10 border border-rose-500/25 text-rose-300 hover:bg-rose-500/20 transition">删除</button>
      </div>
    </div>`;
  }).join('');
}
function confirmAddDevice() {
  const name = document.getElementById('newDevName').value.trim();
  const host = document.getElementById('newDevHost').value.trim();
  const port = parseInt(document.getElementById('newDevPort').value, 10) || 22;
  const username = document.getElementById('newDevUser').value.trim() || 'root';
  const password = document.getElementById('newDevPass').value;
  const remote_dir = document.getElementById('newDevRemote').value.trim() || '/userdata/models';
  if (!host) return showToast('请填写主机地址');
  const editId = document.getElementById('editDeviceId').value;
  if (editId) {
    const d = devices.find(x => x.id === editId);
    if (d) {
      d.name = name || host;
      d.host = host;
      d.port = port;
      d.username = username;
      d.password = password;
      d.remote_dir = remote_dir;
    }
  } else {
    devices.unshift({
      id: _newDeviceId(),
      name: name || host,
      host, port, username, password, remote_dir,
      selected: true, online: null, model: '待下发', last_error: ''
    });
  }
  closeModal('addDeviceModal');
  renderDevices();
  saveDevices();
  showToast(editId ? '设备已更新' : `已添加设备 ${name || host}`);
}
function _artifactBaseName(p) {
  if (!p) return '';
  const s = String(p).replace(/\\/g, '/');
  const i = s.lastIndexOf('/');
  return i >= 0 ? s.slice(i + 1) : s;
}

function getDeployPackageMeta() {
  if (!trainLastArtifact || (!trainLastArtifact.best_pt && !trainLastArtifact.onnx && !trainLastArtifact.rknn && !trainLastArtifact.save_dir)) {
    return null;
  }
  const run = trainLastArtifact.run_name || trainLastArtifact.display_name || 'train';
  const best = trainLastArtifact.best_pt || '';
  const onnx = trainLastArtifact.onnx || '';
  const rknn = trainLastArtifact.rknn || '';
  const packageName = _artifactBaseName(rknn) || _artifactBaseName(onnx) || _artifactBaseName(best) || run;
  return {
    run,
    packageName,
    best_pt: best,
    onnx,
    rknn,
    save_dir: trainLastArtifact.save_dir || ''
  };
}

function syncDeployArtifactUI() {
  const banner = document.getElementById('deployArtifactBanner');
  const title = document.getElementById('deployArtifactTitle');
  const detail = document.getElementById('deployArtifactDetail');
  const chips = document.getElementById('deployArtifactChips');
  const icon = document.getElementById('deployArtifactIcon');
  if (!banner || !title || !detail) return;
  const meta = getDeployPackageMeta();
  banner.classList.remove('border-emerald-500/40', 'bg-emerald-500/5', 'border-amber-500/40', 'bg-amber-500/5', 'border-slate-700', 'border-slate-800');
  if (chips) { chips.classList.add('hidden'); chips.innerHTML = ''; }
  if (!meta) {
    banner.classList.add('border-slate-800');
    title.textContent = '尚未绑定训练产物';
    detail.textContent = '完成训练后自动带入 best.pt / ONNX；也可先去训练页开训。';
    detail.removeAttribute('title');
    if (icon) {
      icon.className = 'w-9 h-9 rounded-xl bg-slate-800/80 border border-slate-700 flex items-center justify-center shrink-0';
      icon.innerHTML = '<svg class="w-4 h-4 text-slate-400" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><path stroke-linecap="round" stroke-linejoin="round" d="M3 7.5h18M6 7.5V18a1.5 1.5 0 001.5 1.5h9A1.5 1.5 0 0018 18V7.5M9 7.5V6a1.5 1.5 0 011.5-1.5h3A1.5 1.5 0 0115 6v1.5"/></svg>';
    }
    return;
  }
  banner.classList.add('border-emerald-500/40', 'bg-emerald-500/5');
  title.textContent = meta.packageName;
  const pathBits = [];
  if (meta.best_pt) pathBits.push(meta.best_pt);
  if (meta.onnx) pathBits.push(meta.onnx);
  if (meta.rknn) pathBits.push(meta.rknn);
  detail.textContent = pathBits.length
    ? pathBits.join('  ·  ')
    : (meta.save_dir || '已绑定训练产物');
  detail.title = detail.textContent;
  if (icon) {
    icon.className = 'w-9 h-9 rounded-xl bg-emerald-500/15 border border-emerald-500/30 flex items-center justify-center shrink-0';
    icon.innerHTML = '<svg class="w-4 h-4 text-emerald-400" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><path stroke-linecap="round" stroke-linejoin="round" d="M9 12l2 2 4-4m-7 7h10a2 2 0 002-2V7a2 2 0 00-2-2H8a2 2 0 00-2 2v10a2 2 0 002 2z"/></svg>';
  }
  if (chips) {
    const chip = (label, ok) =>
      `<span class="text-[10px] px-1.5 py-0.5 rounded-md border ${ok ? 'bg-emerald-500/10 text-emerald-300 border-emerald-500/25' : 'bg-slate-800 text-slate-500 border-slate-700'}">${label}</span>`;
    chips.innerHTML = [
      chip('PT', !!meta.best_pt),
      chip('ONNX', !!meta.onnx),
      chip('RKNN', !!meta.rknn),
      chip('SSH/SFTP', true),
      meta.run ? `<span class="text-[10px] px-1.5 py-0.5 rounded-md bg-slate-800/80 text-slate-400 border border-slate-700 font-mono">${meta.run}</span>` : ''
    ].join('');
    chips.classList.remove('hidden');
    chips.classList.add('flex');
  }
}

function getDeployPayload() {
  const meta = getDeployPackageMeta() || {};
  const files = [];
  if (meta.best_pt) files.push(meta.best_pt);
  if (meta.onnx) files.push(meta.onnx);
  if (meta.rknn) files.push(meta.rknn);
  return {
    devices: devices.filter(d => d.selected && d.host),
    files,
    package_name: meta.packageName || ''
  };
}

function getRknnConvertPayload() {
  const meta = getDeployPackageMeta() || {};
  const platform = document.getElementById('rknnPlatformSelect')?.value || 'rk3588';
  return {
    onnx: meta.onnx || '',
    best_pt: meta.best_pt || '',
    target_platform: platform,
    imgsz: 640,
  };
}

function startRknnConvert() {
  const meta = getDeployPackageMeta();
  if (!meta || (!meta.onnx && !meta.best_pt)) {
    showToast('请先完成训练并绑定 best.pt / ONNX');
    return;
  }
  if (location.protocol !== 'file:') {
    showToast('请在桌面壳中执行 RKNN 转换');
    return;
  }
  const btn = document.getElementById('rknnConvertBtn');
  if (btn) {
    btn.disabled = true;
    btn.textContent = '转换中…';
  }
  appendEdgeLog('<span class="text-blue-400">[RKNN]</span> 开始转换…');
  studioBridge('studio://rknn-convert');
}

function onRknnConvertProgress(info) {
  const msg = (info && info.message) || '转换中…';
  const pct = Number(info && info.percent);
  appendEdgeLog(`<span class="text-blue-400">[RKNN]</span> ${msg}${Number.isFinite(pct) && pct >= 0 ? ` · ${Math.round(pct)}%` : ''}`);
}

function onRknnConvertResult(info) {
  const btn = document.getElementById('rknnConvertBtn');
  if (btn) {
    btn.disabled = false;
    btn.textContent = '转换为 RKNN';
  }
  if (!info) return;
  appendEdgeLog(
    info.ok
      ? `<span class="text-emerald-400">[RKNN]</span> ${info.message || '完成'}`
      : `<span class="text-amber-400">[RKNN]</span> ${info.message || '未完成'}`
  );
  showToast(info.message || (info.ok ? 'RKNN 完成' : 'RKNN 未完成'));
  if (typeof trainLastArtifact === 'object' && trainLastArtifact) {
    if (info.onnx) trainLastArtifact.onnx = info.onnx;
    if (info.rknn) trainLastArtifact.rknn = info.rknn;
  }
  syncDeployArtifactUI();
}

function onRknnProbeResult(info) {
  if (!info) return;
  appendEdgeLog(
    info.available
      ? `<span class="text-emerald-400">[RKNN]</span> ${info.message || '工具链可用'}`
      : `<span class="text-amber-400">[RKNN]</span> ${info.message || '未安装 toolkit2'}`
  );
}

function _setDeployBusy(busy) {
  _deployBusy = !!busy;
  StudioUI.setBusy('deployBtn', busy);
}

function onDeployProgress(info) {
  _setDeployBusy(true);
  const pct = Number(info && info.percent);
  const state = { show: true };
  if (Number.isFinite(pct) && pct >= 0) state.percent = Math.min(100, pct);
  if (info && info.message) state.detail = info.message;
  StudioUI.setProgress(_deployProgressRefs, state);
}

function onDeployResult(info) {
  _setDeployBusy(false);
  StudioUI.setProgress(_deployProgressRefs, {
    show: true,
    percent: 100,
    detail: (info && info.message) || '下发结束'
  });
  if (info && Array.isArray(info.devices)) onDevicesLoaded(info);
  else renderDevices();
  const results = (info && info.results) || [];
  results.forEach(r => {
    appendEdgeLog(
      r.ok
        ? `<span class="text-emerald-400">[${r.name || r.id}]</span> ${r.message || '上传成功'}`
        : `<span class="text-rose-400">[${r.name || r.id}]</span> ${r.message || '失败'}`
    );
  });
  if (!results.length && info && info.message) {
    appendEdgeLog(`<span class="text-blue-400">[系统]</span> ${info.message}`);
  }
  showToast((info && info.message) || (info && info.ok ? '下发完成' : '下发失败'));
  setTimeout(() => {
    if (!_deployBusy) StudioUI.setProgress(_deployProgressRefs, { show: false });
  }, 4000);
}

function deployToEdge() {
  if (_deployBusy) return;
  const meta = getDeployPackageMeta();
  if (!meta) {
    showToast('请先完成训练并生成产物，再下发');
    syncDeployArtifactUI();
    return;
  }
  const targets = devices.filter(d => d.selected && d.host);
  if (!targets.length) {
    showToast('请先添加并勾选设备（需填写主机地址）');
    return;
  }
  if (location.protocol !== 'file:') {
    showToast('请在桌面壳中执行 SSH 下发');
    return;
  }
  const card = document.getElementById('deployProgressCard');
  card.classList.remove('hidden');
  document.getElementById('deployBar').style.width = '0%';
  document.getElementById('deployPercent').textContent = '0%';
  document.getElementById('deployStepText').textContent = `准备经 SSH 下发 ${meta.packageName}…`;
  _setDeployBusy(true);
  appendEdgeLog(`<span class="text-blue-400">[系统]</span> 开始下发 <span class="text-emerald-400">${meta.packageName}</span> → ${targets.length} 台设备`);
  studioBridge('studio://deploy-start');
}
