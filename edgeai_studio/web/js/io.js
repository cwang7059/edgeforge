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
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([JSON.stringify({ format: fmt, annotations: list }, null, 2)], { type:'application/json' }));
  a.download = `edgeai_export_${fmt}.json`; a.click(); closeModal('exportModal'); showToast(`已导出 ${list.length} 条数据`);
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
  if (typeof switchPage === 'function') switchPage('train');
}
function renderDatasetGrid() {
  document.getElementById('dsVerifiedStat').textContent = `${frames.filter(f=>f.status!=='pending').length} / ${frames.length}`;
  document.getElementById('dsTotalCount').textContent = `${frames.length} 张`;
  document.getElementById('dsTotalBoxes').textContent = frames.reduce((a,f)=>a+f.boxes.length, 0);
  if (!frames.length) {
    document.getElementById('datasetGrid').innerHTML =
      `<div class="col-span-full text-center py-10 text-slate-500">暂无样本，请点击「导入本地文件 / 文件夹」</div>`;
    return;
  }
  document.getElementById('datasetGrid').innerHTML = frames.map((f, idx) => `
    <div class="theme-subpanel bg-[#0B0F17] border border-slate-800 rounded-lg overflow-hidden">
      <div class="relative aspect-[4/3] bg-[#1e2022]">${thumbMediaHtml(f, { stroke: 1.1 })}
        ${f.boxes.length ? `<div class="absolute top-1 left-1 px-1 rounded bg-black/65 text-[9px] font-mono text-slate-200 z-[1]">${f.boxes.length}框</div>` : ''}
      </div>
      <div class="p-2 flex justify-between"><span class="font-mono text-[11px] truncate max-w-[90px]">${f.shortName}</span><button onclick="selectFrame(${idx}); switchPage('annotate');" class="text-blue-400">去标注 →</button></div>
    </div>`).join('');
}
