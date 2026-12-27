/** EdgeAI Studio — 标注 IO：保存、导出 YOLO、数据集网格 */
let _exportScopeOverride = null; // 训练页一键开训时临时覆盖导出范围

function getSavePayload() {
  const scope = _exportScopeOverride || document.getElementById('exportScope')?.value || 'labeled';
  return {
    frames: framesForScope(scope).map(f => ({
      path: f.path,
      boxes: f.boxes || [],
      note: f.note || '',
      status: f.status || 'pending',
      vlmText: f.vlmText || ''
    }))
  };
}

function countTrainableFrames() {
  const passOnly = !!(document.getElementById('trainPassOnly') || {}).checked;
  const passList = framesForScope('pass');
  const labeledList = framesForScope('labeled');
  if (passOnly && passList.length) {
    return { scope: 'pass', list: passList, note: '' };
  }
  if (passOnly && !passList.length && labeledList.length) {
    return {
      scope: 'labeled',
      list: labeledList,
      note: '当前无「质检合格」样本，将使用已标注样本生成训练数据',
    };
  }
  if (labeledList.length) {
    return { scope: 'labeled', list: labeledList, note: '' };
  }
  return { scope: 'labeled', list: [], note: '' };
}

let _savingLabels = false;
function studioSaveLabels() {
  if (_savingLabels) { showToast('正在保存，请稍候…'); return; }
  if (!frames.length) { showToast('请先导入图像后再保存'); return; }
  const payload = getSavePayload();
  if (!payload.frames.length) {
    const scope = document.getElementById('exportScope')?.value || 'labeled';
    showToast(scope === 'all'
      ? '没有带本地路径的图像（请用壳导入）'
      : '当前范围内没有已标注样本');
    return;
  }
  _savingLabels = true;
  showToast(`正在保存 ${payload.frames.length} 个标注文件…`);
  studioBridge('studio://save-labels');
}

function onSaveLabelsResult(info) {
  _savingLabels = false;
  if (!info) return;
  const msg = info.message || `已保存 ${info.saved || 0} 个标注文件`;
  showToast(msg);
  if ((info.saved || 0) > 0) closeModal('exportModal');
  if (info.failed > 0 && Array.isArray(info.errors) && info.errors.length) {
    console.warn('[save-labels]', info.errors);
  }
}

let _exportingYolo = false;
let _pendingStartTrainAfterExport = false;
function executeRealExport() {
  const fmt = document.getElementById('exportFormat').value;
  const scope = document.getElementById('exportScope').value;
  const list = framesForScope(scope);
  if (!list.length) {
    showToast(scope === 'all'
      ? '没有带本地路径的图像（请用壳导入）'
      : '当前范围内没有已标注样本');
    return;
  }
  if (fmt === 'yolo') {
    if (_exportingYolo) { showToast('正在导出，请稍候…'); return; }
    if (location.protocol !== 'file:') {
      showToast('请在桌面壳中导出 YOLO 训练工程');
      return;
    }
    _exportingYolo = true;
    showToast(`正在导出 ${list.length} 张为 YOLO 工程…`);
    studioBridge('studio://export-yolo');
    return;
  }
  if (fmt === 'coco') {
    if (_exportingYolo) { showToast('正在导出，请稍候…'); return; }
    if (location.protocol !== 'file:') {
      showToast('请在桌面壳中导出 COCO 工程包');
      return;
    }
    _exportingYolo = true;
    showToast(`正在导出 ${list.length} 张为 COCO 工程…`);
    studioBridge('studio://export-coco');
    return;
  }
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([JSON.stringify({ format: fmt, annotations: list }, null, 2)], { type:'application/json' }));
  a.download = `edgeai_export_${fmt}.json`; a.click(); closeModal('exportModal'); showToast(`已导出 ${list.length} 条数据`);
}

function onExportCocoResult(info) {
  _exportingYolo = false;
  _exportScopeOverride = null;
  if (!info) return;
  if (!info.ok) {
    showToast(info.message || 'COCO 导出失败');
    return;
  }
  closeModal('exportModal');
  showToast(info.message || 'COCO 导出完成');
  if (typeof switchDatasetTab === 'function') _datasetTab = 'exports';
  if (typeof requestExportedDatasetsList === 'function') requestExportedDatasetsList();
  if (info.root) {
    studioBridge(`studio://open-path?path=${encodeURIComponent(info.root)}`);
  }
}

function onExportYoloResult(info) {
  _exportingYolo = false;
  _exportScopeOverride = null;
  const shouldStart = _pendingStartTrainAfterExport;
  _pendingStartTrainAfterExport = false;
  if (!info) return;
  if (!info.ok) {
    showToast(info.message || 'YOLO 导出失败');
    if (shouldStart) {
      _showSlowReason(info.message || '从标注生成训练数据失败，请检查是否有矩形/多边形框。');
    }
    return;
  }
  // 优先用同一次回调里的 dataset，避免竞态
  if (info.dataset && info.dataset.data_yaml) {
    onTrainDatasetPicked(info.dataset);
  } else if (info.data_yaml) {
    onTrainDatasetPicked({
      data_yaml: info.data_yaml,
      display_name: info.root || 'yolo_export',
      image_count: info.image_count || 0,
      label_count: info.label_count || 0,
      class_names: [],
    });
  }
  closeModal('exportModal');
  if (shouldStart) {
    showToast('训练数据已就绪，正在启动训练…');
    if (typeof switchPage === 'function') switchPage('train');
    setTimeout(() => startTraining(), 80);
    return;
  }
  showToast(info.message || 'YOLO 导出完成，已绑定训练数据集');
  if (typeof switchDatasetTab === 'function') {
    // 下次回到数据集页可直接看历史；不打断导出走训练
    _datasetTab = 'exports';
  }
  if (typeof requestExportedDatasetsList === 'function') requestExportedDatasetsList();
  if (typeof switchPage === 'function') switchPage('train');
}

let _datasetTab = 'samples';
let _exportedDatasetsLoading = false;
let _lastDatasetRenderSig = '';

function switchDatasetTab(tab, opts) {
  _datasetTab = tab === 'exports' ? 'exports' : 'samples';
  const samples = document.getElementById('dsPanelSamples');
  const exports = document.getElementById('dsPanelExports');
  const btnS = document.getElementById('ds-tab-samples');
  const btnE = document.getElementById('ds-tab-exports');
  if (samples) samples.classList.toggle('hidden', _datasetTab !== 'samples');
  if (exports) exports.classList.toggle('hidden', _datasetTab !== 'exports');
  const on = 'px-3.5 py-1.5 rounded-md bg-slate-800 text-slate-100 text-[12px] font-medium transition';
  const off = 'px-3.5 py-1.5 rounded-md text-slate-500 hover:text-slate-300 text-[12px] transition';
  if (btnS) btnS.className = _datasetTab === 'samples' ? on : off;
  if (btnE) btnE.className = _datasetTab === 'exports' ? on : off;
  if (_datasetTab === 'exports') requestExportedDatasetsList(opts);
  else if (typeof renderDatasetGrid === 'function') {
    if (!(opts && opts.ifNeeded) || typeof _getDatasetRenderSig !== 'function' || _lastDatasetRenderSig !== _getDatasetRenderSig()) {
      renderDatasetGrid();
    }
  }
}

function requestExportedDatasetsList(opts) {
  const el = document.getElementById('exportedDatasetsList');
  const ifNeeded = !!(opts && opts.ifNeeded);
  if (ifNeeded && ((el && el.dataset.loaded === '1') || _exportedDatasetsLoading)) return;
  if (location.protocol !== 'file:') return;
  if (el && !el.dataset.loaded) {
    el.innerHTML = '<div class="py-6 text-center text-slate-500 text-[13px]">加载中…</div>';
  }
  _exportedDatasetsLoading = true;
  studioBridge('studio://datasets-list');
}

function onExportedDatasetsListed(info) {
  _exportedDatasetsLoading = false;
  const el = document.getElementById('exportedDatasetsList');
  if (!el) return;
  el.dataset.loaded = '1';
  const list = (info && info.ok && Array.isArray(info.datasets)) ? info.datasets : [];
  if (!info || !info.ok) {
    el.innerHTML = `<div class="py-10 text-center text-rose-400 text-[13px]">${(info && info.message) || '加载失败'}</div>`;
    return;
  }
  if (!list.length) {
    el.innerHTML = '<div class="py-10 text-center text-slate-500 text-[13px]">暂无导出记录。在标注页完成导出后会出现在这里。</div>';
    return;
  }
  el.innerHTML = list.map((ds) => {
    const root = String(ds.root || '');
    const isCoco = String(ds.format || '') === 'coco';
    const yaml = String(ds.data_yaml || root);
    const ok = ds.ok !== false;
    const time = _formatExportedDsTime(ds.modified_at);
    const encRoot = encodeURIComponent(root);
    const encYaml = encodeURIComponent(yaml);
    const shortName = String(ds.name || ds.folder_name || '未命名').trim();
    const note = String(ds.note || '').trim();
    const scale = `${ds.image_count || 0} 图 · ${ds.label_count || 0} 标`;
    const primary = isCoco
      ? `<button type="button" class="h-7 px-2.5 rounded-md bg-slate-800 text-[11px] text-slate-200 hover:bg-slate-700 transition" onclick="studioBridge('studio://open-path?path=' + '${encRoot}')">打开目录</button>`
      : `<button type="button" class="h-7 px-2.5 rounded-md bg-blue-600/90 hover:bg-blue-500 text-[11px] text-white font-medium transition" onclick="useExportedDataset(decodeURIComponent('${encYaml}'))">用于训练</button>`;
    const moreBtns = isCoco
      ? `
        <button type="button" class="w-full text-left px-2.5 py-1.5 text-[11px] text-slate-300 hover:bg-slate-800" onclick="editExportedDatasetMeta(decodeURIComponent('${encRoot}'), ${JSON.stringify(shortName)}, ${JSON.stringify(note)})">备注</button>
        <button type="button" class="w-full text-left px-2.5 py-1.5 text-[11px] text-rose-400 hover:bg-rose-950/40" data-ds-root="${encRoot}" data-ds-name="${_escDs(shortName)}" onclick="deleteExportedDataset(decodeURIComponent(this.dataset.dsRoot), this.dataset.dsName)">删除</button>`
      : `
        <button type="button" class="w-full text-left px-2.5 py-1.5 text-[11px] text-slate-300 hover:bg-slate-800" onclick="previewExportedDataset(decodeURIComponent('${encYaml}'))">预览标注</button>
        <button type="button" class="w-full text-left px-2.5 py-1.5 text-[11px] text-slate-300 hover:bg-slate-800" data-ds-yaml="${encYaml}" data-ds-name="${_escDs(shortName)}" onclick="loadExportedDatasetToWorkbench(decodeURIComponent(this.dataset.dsYaml), this.dataset.dsName)">载入工作台</button>
        <button type="button" class="w-full text-left px-2.5 py-1.5 text-[11px] text-slate-300 hover:bg-slate-800" onclick="studioBridge('studio://open-path?path=' + '${encRoot}')">打开目录</button>
        <button type="button" class="w-full text-left px-2.5 py-1.5 text-[11px] text-slate-300 hover:bg-slate-800" onclick="editExportedDatasetMeta(decodeURIComponent('${encRoot}'), ${JSON.stringify(shortName)}, ${JSON.stringify(note)})">备注</button>
        <button type="button" class="w-full text-left px-2.5 py-1.5 text-[11px] text-rose-400 hover:bg-rose-950/40" data-ds-root="${encRoot}" data-ds-name="${_escDs(shortName)}" onclick="deleteExportedDataset(decodeURIComponent(this.dataset.dsRoot), this.dataset.dsName)">删除</button>`;
    return `
      <div class="group grid grid-cols-1 sm:grid-cols-[minmax(0,1.4fr)_7.5rem_5.5rem_6rem_minmax(11rem,auto)] gap-2 sm:gap-3 items-center px-3 py-2.5 hover:bg-slate-900/55 transition" title="${_escDs(root)}">
        <div class="min-w-0">
          <div class="flex items-center gap-2 min-w-0">
            <span class="text-[13px] font-medium text-slate-100 truncate">${_escDs(shortName)}</span>
            <span class="shrink-0 text-[10px] px-1.5 py-0.5 rounded border border-slate-700 text-slate-400">${isCoco ? 'COCO' : 'YOLO'}</span>
            <span class="shrink-0 text-[10px] ${ok ? 'text-emerald-500/90' : 'text-amber-400'}">${ok ? '可用' : '异常'}</span>
          </div>
          ${note ? `<div class="text-[11px] text-slate-500 truncate mt-0.5">${_escDs(note)}</div>` : ''}
        </div>
        <div class="text-[12px] tabular-nums text-slate-400">${_escDs(scale)}</div>
        <div class="text-[12px] tabular-nums text-slate-500">${_escDs(ds.size_label || '—')}</div>
        <div class="text-[12px] tabular-nums text-slate-500">${_escDs(time || '—')}</div>
        <div class="flex items-center justify-end gap-1.5">
          ${primary}
          <details class="relative ds-export-more">
            <summary class="list-none h-7 w-7 inline-flex items-center justify-center rounded-md text-slate-500 hover:text-slate-200 hover:bg-slate-800 cursor-pointer select-none" title="更多">⋯</summary>
            <div class="absolute right-0 top-full mt-1 z-20 min-w-[8.5rem] py-1 rounded-lg border border-slate-700 bg-[#0f1520] shadow-xl shadow-black/40">
              ${moreBtns}
            </div>
          </details>
        </div>
      </div>`;
  }).join('');
}

function _escDs(s) {
  return String(s || '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function _formatExportedDsTime(iso) {
  if (!iso) return '';
  try {
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return String(iso);
    const pad = (n) => String(n).padStart(2, '0');
    return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
  } catch (_) {
    return String(iso);
  }
}

function useExportedDataset(path) {
  const p = String(path || '').trim();
  if (!p) return;
  showToast('正在选用数据集…');
  studioBridge(`studio://datasets-use?path=${encodeURIComponent(p)}`);
}

function onExportedDatasetUseResult(info) {
  if (!info || !info.ok) {
    showToast((info && info.message) || '选用失败');
    return;
  }
  showToast(info.message || '已绑定训练数据集');
  if (typeof switchPage === 'function') switchPage('train');
}

async function deleteExportedDataset(path, name) {
  const p = String(path || '').trim();
  if (!p) return;
  const label = name || p;
  const ok = await studioConfirm(`确定删除导出数据集「${label}」？\n此操作不可恢复。`, {
    title: '删除历史数据集',
    okText: '删除',
    cancelText: '取消',
    danger: true,
  });
  if (!ok) return;
  studioBridge(`studio://datasets-delete?path=${encodeURIComponent(p)}`);
}

function onExportedDatasetDeleted(info) {
  showToast((info && info.message) || (info && info.ok ? '已删除' : '删除失败'));
}

let _previewDatasetPath = '';

function previewExportedDataset(path) {
  const p = String(path || '').trim();
  if (!p) return;
  _previewDatasetPath = p;
  const modal = document.getElementById('datasetPreviewModal');
  const grid = document.getElementById('datasetPreviewGrid');
  const title = document.getElementById('datasetPreviewTitle');
  const meta = document.getElementById('datasetPreviewMeta');
  if (title) title.textContent = '标注预览';
  if (meta) meta.textContent = '正在解析 YOLO 标签…';
  if (grid) grid.innerHTML = '<div class="col-span-full py-10 text-center text-slate-500 text-[13px]">加载中…</div>';
  if (modal) modal.classList.remove('hidden');
  studioBridge(`studio://datasets-preview?path=${encodeURIComponent(p)}&limit=48`);
}

function closeDatasetPreviewModal() {
  closeModal('datasetPreviewModal');
  _previewDatasetPath = '';
}

function onExportedDatasetPreview(info) {
  const grid = document.getElementById('datasetPreviewGrid');
  const title = document.getElementById('datasetPreviewTitle');
  const meta = document.getElementById('datasetPreviewMeta');
  if (!info || !info.ok) {
    if (meta) meta.textContent = (info && info.message) || '预览失败';
    if (grid) grid.innerHTML = `<div class="col-span-full py-10 text-center text-rose-400 text-[13px]">${(info && info.message) || '预览失败'}</div>`;
    return;
  }
  if (title) title.textContent = info.name || '标注预览';
  const shown = info.shown || (info.files || []).length;
  const total = info.total || shown;
  const boxN = (info.files || []).reduce((a, f) => a + ((f.boxes && f.boxes.length) || 0), 0);
  if (meta) {
    meta.textContent = info.truncated
      ? `显示前 ${shown} / 共 ${total} 张 · ${boxN} 框 · 可「载入工作台」查看全部`
      : `${shown} 张 · ${boxN} 框`;
  }
  if (!grid) return;
  const files = info.files || [];
  if (!files.length) {
    grid.innerHTML = '<div class="col-span-full py-10 text-center text-slate-500 text-[13px]">没有样本</div>';
    return;
  }
  grid.innerHTML = files.map((f, idx) => {
    const frame = {
      imgUrl: f.url || '',
      boxes: Array.isArray(f.boxes) ? f.boxes : [],
    };
    const media = (typeof thumbMediaHtml === 'function')
      ? thumbMediaHtml(frame, { stroke: 1.1 })
      : `<img src="${_escDs(f.url)}" class="w-full h-full object-fill"/>`;
    const n = (f.boxes && f.boxes.length) || 0;
    return `
      <div class="theme-subpanel bg-[#0B0F17] border border-slate-800 rounded-lg overflow-hidden">
        <div class="relative aspect-[4/3] bg-[#1e2022]">${media}
          ${n ? `<div class="absolute top-1 left-1 px-1 rounded bg-black/65 text-[9px] font-mono text-slate-200 z-[1]">${n}框</div>` : ''}
        </div>
        <div class="p-2 font-mono text-[11px] text-slate-400 truncate">${_escDs(f.name || `img_${idx + 1}`)}</div>
      </div>`;
  }).join('');
}

function loadExportedDatasetFromPreview() {
  if (!_previewDatasetPath) return;
  loadExportedDatasetToWorkbench(_previewDatasetPath, '');
}

async function loadExportedDatasetToWorkbench(path, name) {
  const p = String(path || '').trim();
  if (!p) return;
  const label = name || p;
  const hasFrames = typeof frames !== 'undefined' && Array.isArray(frames) && frames.length > 0;
  if (hasFrames) {
    const ok = await studioConfirm(
      `载入「${label}」将替换当前工作台样本与标注框。\n未导出的当前修改可能丢失，是否继续？`,
      { title: '载入历史标注', okText: '替换并载入', cancelText: '取消', danger: true }
    );
    if (!ok) return;
  }
  showToast('正在载入历史标注…');
  studioBridge(`studio://datasets-load?path=${encodeURIComponent(p)}&mode=replace`);
}

function onExportedDatasetLoadResult(info) {
  if (!info || !info.ok) {
    showToast((info && info.message) || '载入失败');
    return;
  }
  closeDatasetPreviewModal();
  showToast(info.message || '已载入');
}

function renderDatasetGrid() {
  if (typeof _getDatasetRenderSig === 'function') _lastDatasetRenderSig = _getDatasetRenderSig();
  document.getElementById('dsVerifiedStat').textContent = `${frames.filter(f=>f.status!=='pending').length} / ${frames.length}`;
  document.getElementById('dsTotalCount').textContent = `${frames.length} 张`;
  document.getElementById('dsTotalBoxes').textContent = frames.reduce((a,f)=>a+f.boxes.length, 0);
  if (!frames.length) {
    document.getElementById('datasetGrid').innerHTML =
      `<div class="col-span-full text-center py-10 text-slate-500">暂无样本，请点击「导入本地文件 / 文件夹」</div>`;
    return;
  }
  document.getElementById('datasetGrid').innerHTML = frames.map((f, idx) => `
    <div class="rounded-lg overflow-hidden border border-slate-800 bg-[#0B0F17] hover:border-slate-600 transition">
      <div class="relative aspect-[4/3] bg-[#151a24]">${thumbMediaHtml(f, { stroke: 1.1 })}
        ${f.boxes.length ? `<div class="absolute top-1.5 left-1.5 px-1.5 py-0.5 rounded bg-black/70 text-[10px] tabular-nums text-slate-200 z-[1]">${f.boxes.length}</div>` : ''}
      </div>
      <div class="px-2 py-1.5 flex items-center justify-between gap-2">
        <span class="font-mono text-[11px] text-slate-400 truncate" title="${_escDs(f.fullName || f.shortName)}">${_escDs(f.shortName)}</span>
        <button type="button" onclick="selectFrame(${idx}); switchPage('annotate');" class="shrink-0 text-[11px] text-blue-400 hover:text-blue-300">标注</button>
      </div>
    </div>`).join('');
}

/** 工作台草稿：桌面壳导入（有 path）可自动记忆，重启可恢复 */
let _sessionSaveTimer = null;
let _sessionRestoring = false;

function getSessionPayload() {
  return {
    currentIndex,
    activeLabel,
    currentFilter,
    labels: (labels || []).map((l) => ({
      name: l.name,
      color: l.color,
      visible: l.visible !== false,
    })),
    frames: (frames || []).map((f) => ({
      path: f.path || '',
      shortName: f.shortName || '',
      fullName: f.fullName || '',
      status: f.status || 'pending',
      note: f.note || '',
      vlmText: f.vlmText || '',
      aiEmpty: !!f.aiEmpty,
      boxes: f.boxes || [],
    })),
  };
}

function scheduleSessionSave(immediate) {
  if (_sessionRestoring) return;
  if (location.protocol !== 'file:') return;
  if (typeof studioBridge !== 'function') return;
  if (_sessionSaveTimer) {
    clearTimeout(_sessionSaveTimer);
    _sessionSaveTimer = null;
  }
  const run = () => {
    _sessionSaveTimer = null;
    if (!(frames || []).some((f) => f && f.path)) return;
    studioBridge('studio://session-save');
  };
  if (immediate) run();
  else _sessionSaveTimer = setTimeout(run, 1200);
}

function onSessionSaveResult(info) {
  if (info && info.ok === false && info.message) {
    console.warn('[session-save]', info.message);
  }
}

function onSessionClearResult() { /* silent */ }

async function onStudioSessionLoaded(payload) {
  if (!payload || !payload.ok || !Array.isArray(payload.frames) || !payload.frames.length) return;
  if ((frames || []).length) return;
  const n = payload.frames.length;
  const miss = payload.missing
    ? `\n（另有 ${payload.missing} 张原文件已找不到）`
    : '';
  showToast(`发现上次标注草稿（${n} 张），请确认是否恢复`);
  const ok = await studioConfirm(
    `检测到未完成的标注工作台：${n} 张图像。${miss}\n\n恢复后可继续上次的标签、框与质检进度。`,
    { title: '恢复工作台', okText: '恢复上次', cancelText: '重新开始' }
  );
  if (!ok) {
    const drop = await studioConfirm(
      '确定放弃上次进度并清空草稿？\n此操作不可撤销，需重新导入素材。',
      { title: '确认重新开始', okText: '清空并重新开始', cancelText: '返回', danger: true }
    );
    if (!drop) {
      // 返回后再问一次主确认，避免误点「重新开始」直接丢草稿
      return onStudioSessionLoaded(payload);
    }
    studioBridge('studio://session-clear');
    showToast('已清空草稿，可重新导入素材');
    return;
  }
  _sessionRestoring = true;
  try {
    labels = [];
    const labelNames = [];
    (payload.labels || []).forEach((l) => {
      if (!l || !l.name) return;
      labels.push({
        name: String(l.name),
        color: l.color || palette[labels.length % palette.length],
        visible: l.visible !== false,
      });
      labelNames.push(l.name);
    });
    frames = payload.frames.map((f, i) => {
      const boxes = Array.isArray(f.boxes) ? f.boxes : [];
      boxes.forEach((b) => { if (b && b.label) labelNames.push(b.label); });
      return {
        id: i + 1,
        shortName: f.shortName || String(f.name || '').slice(0, 12) || `img_${i + 1}`,
        fullName: f.fullName || f.name || f.path || `image_${i + 1}`,
        status: (f.status === 'pass' || f.status === 'reject' || f.status === 'pending')
          ? f.status
          : 'pending',
        imgUrl: f.url || '',
        path: f.path || '',
        vlmText: f.vlmText || '',
        note: f.note || '',
        aiEmpty: !!f.aiEmpty,
        boxes,
      };
    });
    if (typeof mergeImportedLabels === 'function') mergeImportedLabels(labelNames, true);
    if (payload.activeLabel && labels.some((l) => l.name === payload.activeLabel)) {
      activeLabel = payload.activeLabel;
    } else if (!activeLabel && labels.length) {
      activeLabel = labels[0].name;
    }
    currentIndex = Math.max(0, Math.min(Number(payload.currentIndex) || 0, frames.length - 1));
    if (typeof syncAllBoxColorsFromLabels === 'function') syncAllBoxColorsFromLabels();
    if (typeof switchPage === 'function') switchPage('annotate', true, { skipRender: true });
    selectFrame(currentIndex);
    if (typeof setFilter === 'function' && ['all', 'pending', 'pass', 'reject'].includes(payload.currentFilter)) {
      setFilter(payload.currentFilter);
    }
    showToast(payload.missing
      ? `已恢复 ${frames.length} 张（缺 ${payload.missing} 张）`
      : `已恢复上次工作台 · ${frames.length} 张`);
  } finally {
    _sessionRestoring = false;
    scheduleSessionSave(true);
  }
}

function tryRestoreAnnotateSession() {
  if (location.protocol !== 'file:') return;
  if (typeof studioBridge !== 'function') return;
  studioBridge('studio://session-load');
}
