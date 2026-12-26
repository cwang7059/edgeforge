/** Local management hub: tasks / archives / train runs / storage / backup. */

let _manageTab = 'tasks';
let _pendingTaskPayload = null;
let _currentTaskId = '';
let _tasksCache = [];

function switchManageTab(tab) {
  _manageTab = tab || 'tasks';
  const panels = {
    tasks: 'mgmtPanelTasks',
    timeline: 'mgmtPanelTimeline',
    archives: 'mgmtPanelArchives',
    trains: 'mgmtPanelTrains',
    storage: 'mgmtPanelStorage',
    backup: 'mgmtPanelBackup',
  };
  Object.keys(panels).forEach((k) => {
    const el = document.getElementById(panels[k]);
    if (el) el.classList.toggle('hidden', k !== _manageTab);
    const btn = document.getElementById(`mgmt-tab-${k}`);
    if (!btn) return;
    btn.className = k === _manageTab
      ? 'px-2.5 py-1 rounded-md bg-blue-600 text-white text-[12px] font-medium'
      : 'px-2.5 py-1 rounded-md text-slate-400 hover:text-blue-400 text-[12px]';
  });
  if (_manageTab === 'tasks') requestTasksList();
  else if (_manageTab === 'timeline') requestHistoryList(_historyFilter);
  else if (_manageTab === 'archives') requestArchivesList();
  else if (_manageTab === 'trains') requestTrainRunsList();
  else if (_manageTab === 'storage') requestStorageStats();
  else if (_manageTab === 'backup') requestBackupsList();
}

function openHistoryModal() {
  const el = document.getElementById('historyModal');
  if (!el) return;
  el.classList.remove('hidden');
  switchManageTab(_manageTab || 'tasks');
}

function getTaskPayload() {
  return _pendingTaskPayload || { name: '', note: '' };
}

function requestTasksList() {
  const el = document.getElementById('tasksList');
  if (el) el.innerHTML = '<div class="px-4 py-8 text-center text-slate-500 text-[13px]">加载中…</div>';
  studioBridge('studio://tasks-list');
}

function onTasksListed(info) {
  const el = document.getElementById('tasksList');
  const banner = document.getElementById('currentTaskBanner');
  if (!info || !info.ok) {
    if (el) el.innerHTML = `<div class="py-8 text-center text-rose-400 text-[13px]">${(info && info.message) || '加载失败'}</div>`;
    return;
  }
  _currentTaskId = String(info.current_id || '');
  const list = Array.isArray(info.tasks) ? info.tasks : [];
  _tasksCache = list;
  const cur = list.find((t) => String(t.id) === _currentTaskId);
  if (banner) {
    banner.textContent = cur
      ? `当前任务：${cur.name}${cur.annotator ? ' · ' + cur.annotator : ''}${cur.location ? ' · ' + cur.location : ''}`
      : '当前任务：未选择（导出/训练/归档将不挂到批次）';
  }
  if (!el) return;
  if (!list.length) {
    el.innerHTML = '<div class="py-8 text-center text-slate-500 text-[13px]">暂无任务。先新建一个批次，再导出/训练即可自动挂接。</div>';
    return;
  }
  el.innerHTML = list.map((t) => {
    const isCur = String(t.id) === _currentTaskId;
    const qc = (t.qc && typeof t.qc === 'object') ? t.qc : {};
    const qcLine = qc.frames
      ? `质检 ${qc.pass || 0}/${qc.verified || 0} 通过 · 框 ${qc.boxes || 0}${qc.pass_rate != null ? ' · ' + qc.pass_rate + '%' : ''}`
      : '尚未写入质检汇总';
    const meta = [t.source, t.location, t.shift, t.annotator].filter(Boolean).join(' · ');
    const nDs = (t.dataset_roots || []).length;
    const nTr = (t.train_run_roots || []).length;
    const nAr = (t.archive_roots || []).length;
    const tid = encodeURIComponent(t.id);
    return `
      <div class="theme-subpanel px-3.5 py-3 rounded-xl border ${isCur ? 'border-blue-500/50 bg-blue-950/20' : 'border-slate-800 bg-[#0B0F17]'} space-y-2">
        <div class="flex gap-3 items-start">
          <div class="flex-1 min-w-0 space-y-1">
            <div class="flex items-center gap-2 flex-wrap">
              <span class="text-[13px] font-medium truncate">${_escMgmt(t.name)}</span>
              ${isCur ? '<span class="text-[10px] text-blue-400">当前</span>' : ''}
              ${t.recommended_train ? '<span class="text-[10px] text-emerald-400">已推权重</span>' : ''}
            </div>
            <div class="text-[11px] text-slate-500">${_escMgmt(meta || '无来源/地点元数据')}</div>
            <div class="text-[11px] text-slate-400">${_escMgmt(qcLine)} · 导出 ${nDs} · 训练 ${nTr} · 归档 ${nAr}</div>
            ${t.note ? `<div class="text-[11px] text-slate-500 truncate">${_escMgmt(t.note)}</div>` : ''}
          </div>
        </div>
        <div class="flex flex-wrap gap-1.5">
          ${!isCur ? `<button type="button" class="px-2 py-1 rounded-md text-[11px] bg-blue-600/20 border border-blue-500/40 text-blue-400" onclick="studioBridge('studio://tasks-set-current?id=${tid}')">设为当前</button>` : ''}
          <button type="button" class="px-2 py-1 rounded-md text-[11px] bg-slate-800 border border-slate-700 text-slate-300" onclick="editTaskMeta('${tid}')">元数据</button>
          <button type="button" class="px-2 py-1 rounded-md text-[11px] bg-violet-600/15 border border-violet-500/30 text-violet-300" onclick="showTaskLineage('${tid}')">血缘</button>
          <button type="button" class="px-2 py-1 rounded-md text-[11px] bg-rose-600/15 border border-rose-500/30 text-rose-400" onclick="deleteStudioTask('${tid}', '${_escMgmt(t.name).replace(/'/g, '')}')">删除</button>
        </div>
      </div>`;
  }).join('');
}

async function createStudioTask() {
  const name = await studioPrompt('任务/批次名称：', '', { title: '新建任务', okText: '创建' });
  if (name === null) return;
  if (!String(name || '').trim()) {
    showToast('请填写名称');
    return;
  }
  const note = await studioPrompt('备注（可空）：', '', { title: '任务备注', okText: '下一步' });
  if (note === null) return;
  const source = await studioPrompt('数据来源（可空）：', '', { title: '元数据', okText: '下一步' });
  if (source === null) return;
  const location = await studioPrompt('地点（可空）：', '', { title: '元数据', okText: '下一步' });
  if (location === null) return;
  const shift = await studioPrompt('班次（可空）：', '', { title: '元数据', okText: '下一步' });
  if (shift === null) return;
  const annotator = await studioPrompt('标注人（可空）：', '', { title: '元数据', okText: '创建' });
  if (annotator === null) return;
  _pendingTaskPayload = {
    name: String(name || '').trim(),
    note: String(note || '').trim(),
    source: String(source || '').trim(),
    location: String(location || '').trim(),
    shift: String(shift || '').trim(),
    annotator: String(annotator || '').trim(),
  };
  studioBridge('studio://tasks-create');
}

async function editTaskMeta(tidEnc) {
  const tid = decodeURIComponent(tidEnc || '');
  const cur = _tasksCache.find((t) => String(t.id) === tid) || {};
  const name = await studioPrompt('任务名称：', cur.name || '', { title: '编辑元数据', okText: '下一步' });
  if (name === null) return;
  if (!String(name || '').trim()) {
    showToast('名称不能为空');
    return;
  }
  const note = await studioPrompt('备注：', cur.note || '', { title: '编辑元数据', okText: '下一步' });
  if (note === null) return;
  const source = await studioPrompt('数据来源：', cur.source || '', { title: '编辑元数据', okText: '下一步' });
  if (source === null) return;
  const location = await studioPrompt('地点：', cur.location || '', { title: '编辑元数据', okText: '下一步' });
  if (location === null) return;
  const shift = await studioPrompt('班次：', cur.shift || '', { title: '编辑元数据', okText: '下一步' });
  if (shift === null) return;
  const annotator = await studioPrompt('标注人：', cur.annotator || '', { title: '编辑元数据', okText: '保存' });
  if (annotator === null) return;
  _pendingTaskPayload = {
    id: tid,
    name: String(name || '').trim(),
    note: String(note || '').trim(),
    source: String(source || '').trim(),
    location: String(location || '').trim(),
    shift: String(shift || '').trim(),
    annotator: String(annotator || '').trim(),
  };
  studioBridge('studio://tasks-update');
}

function onTaskMutated(info) {
  _pendingTaskPayload = null;
  showToast((info && info.message) || (info && info.ok ? '已更新' : '操作失败'));
  if (info && info.ok && Array.isArray(info.tasks)) onTasksListed(info);
  else if (info && info.ok) requestTasksList();
}

async function deleteStudioTask(tidEnc, name) {
  const tid = decodeURIComponent(tidEnc || '');
  const ok = await studioConfirm(`删除任务「${name || tid}」？仅删登记，不删磁盘文件。`, {
    title: '删除任务', okText: '删除', cancelText: '取消', danger: true,
  });
  if (!ok) return;
  studioBridge(`studio://tasks-delete?id=${encodeURIComponent(tid)}`);
}

function showTaskLineage(tidEnc) {
  const tid = decodeURIComponent(tidEnc || '');
  studioBridge(`studio://tasks-lineage?id=${encodeURIComponent(tid)}`);
}

function onTaskLineage(info) {
  const box = document.getElementById('taskLineageBox');
  if (!box) return;
  if (!info || !info.ok) {
    box.classList.remove('hidden');
    box.innerHTML = `<div class="text-rose-400">${(info && info.message) || '血缘加载失败'}</div>`;
    return;
  }
  const L = info.lineage || {};
  const task = info.task || {};
  const row = (label, paths) => {
    const arr = Array.isArray(paths) ? paths : [];
    if (!arr.length) return `<div><span class="text-slate-500">${label}</span>：无</div>`;
    return `<div><span class="text-slate-500">${label}</span>：${arr.map((p) => {
      const enc = encodeURIComponent(p);
      const short = String(p).split(/[/\\]/).filter(Boolean).slice(-2).join('/');
      return `<button type="button" class="text-blue-400 hover:underline mr-2" onclick="studioBridge('studio://open-path?path=${enc}')">${_escMgmt(short || p)}</button>`;
    }).join('')}</div>`;
  };
  box.classList.remove('hidden');
  box.innerHTML = `
    <div class="text-[13px] text-slate-200 font-medium mb-1">血缘 · ${_escMgmt(task.name)}</div>
    ${row('归档', L.archives)}
    ${row('导出', L.datasets)}
    ${row('训练', L.trains)}
    <div><span class="text-slate-500">推荐权重</span>：${L.recommended_train
      ? `<button type="button" class="text-emerald-400 hover:underline" onclick="studioBridge('studio://open-path?path=${encodeURIComponent(L.recommended_train)}')">${_escMgmt(String(L.recommended_train).split(/[/\\\\]/).filter(Boolean).slice(-2).join('/') || L.recommended_train)}</button>`
      : '未标记'}</div>`;
}

function getQcSummaryPayload() {
  const list = (typeof frames !== 'undefined' && Array.isArray(frames)) ? frames : [];
  return {
    frames: list.map((f) => ({
      status: f.status || '',
      boxes: Array.isArray(f.boxes) ? f.boxes.map((b) => ({ label: (b && b.label) || 'object' })) : [],
    })),
  };
}

function saveCurrentTaskQc() {
  if (!_currentTaskId) {
    showToast('请先创建或选择当前任务');
    return;
  }
  showToast('正在汇总质检…');
  studioBridge('studio://tasks-qc-save');
}

function onQcSummarySaved(info) {
  showToast((info && info.message) || (info && info.ok ? '质检已写入' : '写入失败'));
  if (info && info.ok && Array.isArray(info.tasks)) onTasksListed(info);
}

function getArchiveSavePayload() {
  const session = (typeof getSessionPayload === 'function') ? getSessionPayload() : {};
  return { name: _pendingArchiveName || '', session };
}

let _pendingArchiveName = '';

async function saveNamedArchive() {
  const name = await studioPrompt('为此次标注会话起一个名字（便于以后恢复）：', '', {
    title: '归档当前工作台',
    okText: '归档',
    cancelText: '取消',
  });
  if (name === null) return;
  _pendingArchiveName = String(name || '').trim();
  showToast('正在归档…');
  studioBridge('studio://archive-save');
}

function onArchiveSaveResult(info) {
  _pendingArchiveName = '';
  showToast((info && info.message) || (info && info.ok ? '已归档' : '归档失败'));
  if (info && info.ok) requestArchivesList();
}

function requestArchivesList() {
  const el = document.getElementById('archivesList');
  if (el) el.innerHTML = '<div class="px-4 py-8 text-center text-slate-500 text-[13px]">加载中…</div>';
  studioBridge('studio://archive-list');
}

function onArchivesListed(info) {
  const el = document.getElementById('archivesList');
  if (!el) return;
  const list = (info && info.ok && Array.isArray(info.archives)) ? info.archives : [];
  if (!info || !info.ok) {
    el.innerHTML = `<div class="py-8 text-center text-rose-400 text-[13px]">${(info && info.message) || '加载失败'}</div>`;
    return;
  }
  if (!list.length) {
    el.innerHTML = '<div class="py-8 text-center text-slate-500 text-[13px]">暂无归档。可把当前工作台命名保存，之后一键恢复。</div>';
    return;
  }
  el.innerHTML = list.map((a) => {
    const enc = encodeURIComponent(a.root || a.path || '');
    const time = (typeof _formatHistoryTime === 'function') ? _formatHistoryTime(a.modified_at) : (a.modified_at || '');
    return `
      <div class="theme-subpanel px-3.5 py-3 rounded-xl border border-slate-800 bg-[#0B0F17] flex gap-3 items-start">
        <div class="flex-1 min-w-0 space-y-1">
          <div class="text-[13px] font-medium truncate">${_escMgmt(a.name)}</div>
          <div class="text-[12px] text-slate-400">样本 ${a.frame_count || 0} · 框 ${a.box_count || 0} · ${time}</div>
        </div>
        <div class="flex gap-1.5 shrink-0">
          <button type="button" class="px-2 py-1 rounded-md text-[11px] bg-blue-600/20 border border-blue-500/40 text-blue-400" onclick="loadArchiveToWorkbench(decodeURIComponent('${enc}'), '${_escMgmt(a.name).replace(/'/g, '')}')">恢复</button>
          <button type="button" class="px-2 py-1 rounded-md text-[11px] bg-slate-800 border border-slate-700 text-slate-300" onclick="studioBridge('studio://open-path?path=' + '${enc}')">打开</button>
          <button type="button" class="px-2 py-1 rounded-md text-[11px] bg-rose-600/15 border border-rose-500/30 text-rose-400" data-root="${enc}" data-name="${_escMgmt(a.name)}" onclick="deleteArchiveItem(decodeURIComponent(this.dataset.root), this.dataset.name)">删除</button>
        </div>
      </div>`;
  }).join('');
}

async function loadArchiveToWorkbench(path, name) {
  const has = typeof frames !== 'undefined' && frames.length > 0;
  if (has) {
    const ok = await studioConfirm(`恢复归档「${name || ''}」将替换当前工作台，是否继续？`, {
      title: '恢复归档', okText: '恢复', cancelText: '取消', danger: true,
    });
    if (!ok) return;
  }
  showToast('正在恢复归档…');
  studioBridge(`studio://archive-load?path=${encodeURIComponent(path)}`);
}

function onArchiveLoadResult(info) {
  showToast((info && info.message) || (info && info.ok ? '已恢复' : '恢复失败'));
  if (info && info.ok) {
    closeHistoryModal();
    if (typeof switchPage === 'function') switchPage('annotate');
  }
}

async function deleteArchiveItem(path, name) {
  const ok = await studioConfirm(`删除归档「${name || path}」？不可恢复。`, {
    title: '删除归档', okText: '删除', cancelText: '取消', danger: true,
  });
  if (!ok) return;
  studioBridge(`studio://archive-delete?path=${encodeURIComponent(path)}`);
}

function onArchiveDeleted(info) {
  showToast((info && info.message) || (info && info.ok ? '已删除' : '删除失败'));
}

function requestTrainRunsList() {
  const el = document.getElementById('trainRunsList');
  if (el) el.innerHTML = '<div class="px-4 py-8 text-center text-slate-500 text-[13px]">加载中…</div>';
  studioBridge('studio://train-runs-list');
}

function onTrainRunsListed(info) {
  const el = document.getElementById('trainRunsList');
  if (!el) return;
  const list = (info && info.ok && Array.isArray(info.runs)) ? info.runs : [];
  if (!list.length) {
    el.innerHTML = '<div class="py-8 text-center text-slate-500 text-[13px]">暂无训练产物。</div>';
    return;
  }
  el.innerHTML = list.map((r) => {
    const enc = encodeURIComponent(r.root || '');
    const time = (typeof _formatHistoryTime === 'function') ? _formatHistoryTime(r.modified_at) : '';
    return `
      <div class="theme-subpanel px-3.5 py-3 rounded-xl border border-slate-800 bg-[#0B0F17] flex gap-3 items-start">
        <div class="flex-1 min-w-0 space-y-1">
          <div class="flex items-center gap-2">
            <span class="text-[13px] font-medium truncate">${_escMgmt(r.name)}</span>
            ${r.has_weights ? '<span class="text-[10px] text-emerald-400">有权重</span>' : '<span class="text-[10px] text-slate-500">无 best</span>'}
          </div>
          <div class="text-[12px] text-slate-400">${r.size_label || ''} · ${time}</div>
        </div>
        <div class="flex flex-wrap gap-1.5 shrink-0 justify-end">
          <button type="button" class="px-2 py-1 rounded-md text-[11px] bg-emerald-600/15 border border-emerald-500/30 text-emerald-400" data-root="${enc}" onclick="recommendTrainRun(decodeURIComponent(this.dataset.root))">推荐给当前任务</button>
          <button type="button" class="px-2 py-1 rounded-md text-[11px] bg-slate-800 border border-slate-700 text-slate-300" onclick="studioBridge('studio://open-path?path=' + '${enc}')">打开</button>
          <button type="button" class="px-2 py-1 rounded-md text-[11px] bg-rose-600/15 border border-rose-500/30 text-rose-400" data-root="${enc}" data-name="${_escMgmt(r.name)}" onclick="deleteTrainRunItem(decodeURIComponent(this.dataset.root), this.dataset.name)">删除</button>
        </div>
      </div>`;
  }).join('');
}

function recommendTrainRun(path) {
  if (!path) return;
  studioBridge(`studio://tasks-recommend-train?path=${encodeURIComponent(path)}`);
}

async function deleteTrainRunItem(path, name) {
  const ok = await studioConfirm(`删除训练产物「${name || path}」？`, {
    title: '删除训练产物', okText: '删除', cancelText: '取消', danger: true,
  });
  if (!ok) return;
  studioBridge(`studio://train-runs-delete?path=${encodeURIComponent(path)}`);
}

function onTrainRunDeleted(info) {
  showToast((info && info.message) || (info && info.ok ? '已删除' : '删除失败'));
}

function requestStorageStats() {
  studioBridge('studio://storage-stats');
}

function onStorageStats(info) {
  const el = document.getElementById('storageStatsList');
  const total = document.getElementById('storageTotalLabel');
  if (total) total.textContent = `合计占用 ${info && info.total_label ? info.total_label : '—'}`;
  if (!el) return;
  const items = (info && info.items) || [];
  if (!items.length) {
    el.innerHTML = '<div class="py-8 text-center text-slate-500 text-[13px]">无数据</div>';
    return;
  }
  el.innerHTML = items.map((it) => `
    <div class="theme-subpanel px-3.5 py-3 rounded-xl border border-slate-800 bg-[#0B0F17] flex justify-between gap-3">
      <div class="min-w-0">
        <div class="text-[13px] font-medium">${_escMgmt(it.label)}</div>
        <div class="text-[10px] font-mono text-slate-500 truncate" title="${_escMgmt(it.path)}">${_escMgmt(it.path)}</div>
      </div>
      <div class="text-[13px] font-mono text-blue-400 shrink-0">${_escMgmt(it.size_label)}</div>
    </div>`).join('');
}

async function cleanupStorageTarget(target, keep) {
  const labels = { datasets: '导出数据集', train_runs: '训练产物', video_frames: '视频抽帧' };
  const tip = keep > 0
    ? `清理「${labels[target] || target}」，仅保留最新 ${keep} 个目录？`
    : `清空「${labels[target] || target}」下全部子目录？`;
  const ok = await studioConfirm(tip, {
    title: '清理存储', okText: '清理', cancelText: '取消', danger: true,
  });
  if (!ok) return;
  studioBridge(`studio://storage-cleanup?target=${encodeURIComponent(target)}&keep=${encodeURIComponent(keep)}`);
}

function onStorageCleanupResult(info) {
  showToast((info && info.message) || (info && info.ok ? '清理完成' : '清理失败'));
}

async function createStudioBackup(full) {
  const ok = await studioConfirm(
    full
      ? '完整备份可能很大（含数据集与训练产物），继续？'
      : '创建轻量备份（偏好/设备/复盘库/会话归档）？',
    { title: '本地备份', okText: '开始备份', cancelText: '取消' }
  );
  if (!ok) return;
  const hint = document.getElementById('backupResultHint');
  if (hint) hint.textContent = '正在打包…';
  showToast('正在备份…');
  studioBridge(`studio://backup-create?full=${full ? '1' : '0'}`);
}

function onBackupResult(info) {
  const hint = document.getElementById('backupResultHint');
  if (hint) hint.textContent = (info && info.message) || '备份结束';
  showToast((info && info.message) || (info && info.ok ? '备份完成' : '备份失败'));
  if (info && info.ok) requestBackupsList();
}

function requestBackupsList() {
  const el = document.getElementById('backupsList');
  if (el) el.innerHTML = '<div class="px-4 py-8 text-center text-slate-500 text-[13px]">加载中…</div>';
  studioBridge('studio://backup-list');
}

function onBackupsListed(info) {
  const el = document.getElementById('backupsList');
  if (!el) return;
  const list = (info && info.ok && Array.isArray(info.backups)) ? info.backups : [];
  if (!info || !info.ok) {
    el.innerHTML = `<div class="py-8 text-center text-rose-400 text-[13px]">${(info && info.message) || '加载失败'}</div>`;
    return;
  }
  if (!list.length) {
    el.innerHTML = '<div class="py-8 text-center text-slate-500 text-[13px]">暂无备份包。</div>';
    return;
  }
  el.innerHTML = list.map((b) => {
    const enc = encodeURIComponent(b.path || '');
    const time = (typeof _formatHistoryTime === 'function') ? _formatHistoryTime(b.modified_at) : (b.modified_at || '');
    return `
      <div class="theme-subpanel px-3.5 py-3 rounded-xl border border-slate-800 bg-[#0B0F17] flex gap-3 items-start">
        <div class="flex-1 min-w-0 space-y-1">
          <div class="text-[13px] font-medium truncate font-mono">${_escMgmt(b.name)}</div>
          <div class="text-[12px] text-slate-400">${b.size_label || ''} · ${time}</div>
        </div>
        <div class="flex gap-1.5 shrink-0">
          <button type="button" class="px-2 py-1 rounded-md text-[11px] bg-emerald-600/15 border border-emerald-500/30 text-emerald-400" data-path="${enc}" onclick="verifyStudioBackup(decodeURIComponent(this.dataset.path))">校验</button>
          <button type="button" class="px-2 py-1 rounded-md text-[11px] bg-slate-800 border border-slate-700 text-slate-300" onclick="studioBridge('studio://open-path?path=' + '${enc}')">打开</button>
        </div>
      </div>`;
  }).join('');
}

function verifyStudioBackup(path) {
  if (!path) return;
  showToast('正在校验备份…');
  studioBridge(`studio://backup-verify?path=${encodeURIComponent(path)}`);
}

function onBackupVerified(info) {
  const hint = document.getElementById('backupResultHint');
  const msg = (info && info.message) || (info && info.ok ? '校验通过' : '校验失败');
  if (hint) hint.textContent = msg;
  showToast(msg);
}

function getDatasetMetaPayload() {
  return _pendingDatasetMeta || { path: '', name: '', note: '' };
}

let _pendingDatasetMeta = null;

async function editExportedDatasetMeta(path, name, note) {
  const n = await studioPrompt('数据集显示名称：', name || '', {
    title: '重命名 / 备注',
    okText: '下一步',
  });
  if (n === null) return;
  const note2 = await studioPrompt('备注（可空）：', note || '', {
    title: '数据集备注',
    okText: '保存',
  });
  if (note2 === null) return;
  _pendingDatasetMeta = { path, name: String(n || '').trim(), note: String(note2 || '').trim() };
  studioBridge('studio://datasets-meta');
}

function onDatasetMetaSaved(info) {
  _pendingDatasetMeta = null;
  showToast((info && info.message) || (info && info.ok ? '已保存' : '保存失败'));
}

function requestPretrainedList() {
  const el = document.getElementById('pretrainedList');
  if (el) {
    el.classList.remove('hidden');
    el.innerHTML = '<div class="py-2 text-center text-slate-500 text-[12px]">加载中…</div>';
  }
  studioBridge('studio://pretrained-list');
}

function onPretrainedListed(info) {
  const el = document.getElementById('pretrainedList');
  if (!el) return;
  el.classList.remove('hidden');
  const list = (info && info.ok && Array.isArray(info.weights)) ? info.weights : [];
  if (!info || !info.ok) {
    el.innerHTML = `<div class="py-2 text-center text-rose-400 text-[12px]">${(info && info.message) || '加载失败'}</div>`;
    return;
  }
  if (!list.length) {
    el.innerHTML = '<div class="py-2 text-center text-slate-500 text-[12px]">暂无缓存权重（userdata/pretrained）</div>';
    return;
  }
  el.innerHTML = list.map((w) => {
    const enc = encodeURIComponent(w.path || '');
    return `
      <div class="flex items-center gap-2 text-[12px] px-2 py-1.5 rounded-md bg-[#0B0F17] border border-slate-800">
        <div class="min-w-0 flex-1">
          <div class="font-mono truncate text-slate-200">${_escMgmt(w.name)}</div>
          <div class="text-[10px] text-slate-500">${w.size_label || ''}</div>
        </div>
        <button type="button" class="px-1.5 py-0.5 rounded text-[10px] text-slate-400 hover:text-white" onclick="studioBridge('studio://open-path?path=' + '${enc}')">打开</button>
        <button type="button" class="px-1.5 py-0.5 rounded text-[10px] text-rose-400" data-path="${enc}" data-name="${_escMgmt(w.name)}" onclick="deletePretrainedWeight(decodeURIComponent(this.dataset.path), this.dataset.name)">删除</button>
      </div>`;
  }).join('');
}

async function deletePretrainedWeight(path, name) {
  const ok = await studioConfirm(`删除缓存权重「${name || path}」？下次训练会重新下载。`, {
    title: '删除权重缓存', okText: '删除', cancelText: '取消', danger: true,
  });
  if (!ok) return;
  studioBridge(`studio://pretrained-delete?path=${encodeURIComponent(path)}`);
}

function onPretrainedDeleted(info) {
  showToast((info && info.message) || (info && info.ok ? '已删除' : '删除失败'));
}

function _escMgmt(s) {
  return String(s || '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}
