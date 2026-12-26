/** Local SQLite history retrospective UI (timeline tab). */

let _historyFilter = 'all';
let _historyEvents = [];

function closeHistoryModal() {
  closeModal('historyModal');
}

function setHistoryFilter(kind) {
  _historyFilter = kind || 'all';
  ['all', 'annotate', 'train', 'deploy', 'ops'].forEach((k) => {
    const btn = document.getElementById(`hist-flt-${k}`);
    if (!btn) return;
    btn.className = k === _historyFilter
      ? 'px-2 py-1 rounded-md bg-blue-600 text-white text-[11px] font-medium'
      : 'px-2 py-1 rounded-md text-slate-400 hover:text-blue-400 text-[11px]';
  });
  requestHistoryList(_historyFilter);
}

function requestHistoryList(kind) {
  const list = document.getElementById('historyList');
  if (list) {
    list.innerHTML = '<div class="px-4 py-8 text-center text-slate-500 text-[13px]">加载中…</div>';
  }
  const q = kind && kind !== 'all' ? `?kind=${encodeURIComponent(kind)}` : '';
  studioBridge(`studio://history-list${q}`);
}

function onHistoryListed(info) {
  if (!info || !info.ok) {
    const list = document.getElementById('historyList');
    if (list) {
      list.innerHTML = `<div class="px-4 py-8 text-center text-rose-400 text-[13px]">${(info && info.message) || '加载失败'}</div>`;
    }
    return;
  }
  _historyEvents = Array.isArray(info.events) ? info.events : [];
  renderHistoryList(_historyEvents);
}

function _historyKindLabel(kind) {
  const map = {
    annotate_save: '保存标注',
    annotate_export: '导出 YOLO',
    train: '训练',
    deploy: '部署',
    import: '导入',
    archive: '会话归档',
    backup: '备份',
    cleanup: '清理',
  };
  return map[kind] || kind || '事件';
}

function _historyKindTone(kind) {
  if (kind === 'annotate_save' || kind === 'annotate_export' || kind === 'archive' || kind === 'import') {
    return 'bg-emerald-500/15 text-emerald-400 border-emerald-500/30';
  }
  if (kind === 'train') return 'bg-blue-500/15 text-blue-400 border-blue-500/30';
  if (kind === 'deploy') return 'bg-violet-500/15 text-violet-400 border-violet-500/30';
  if (kind === 'backup' || kind === 'cleanup') return 'bg-amber-500/15 text-amber-400 border-amber-500/30';
  return 'bg-slate-500/15 text-slate-400 border-slate-500/30';
}

function _formatHistoryTime(iso) {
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

function renderHistoryList(events) {
  const list = document.getElementById('historyList');
  if (!list) return;
  const q = String(document.getElementById('historySearchInput')?.value || '').trim().toLowerCase();
  let rows = Array.isArray(events) ? events : [];
  if (q) {
    rows = rows.filter((ev) => {
      const blob = `${ev.title || ''} ${ev.summary || ''} ${ev.path || ''} ${ev.kind || ''}`.toLowerCase();
      return blob.includes(q);
    });
  }
  if (!rows.length) {
    list.innerHTML = '<div class="px-4 py-10 text-center text-slate-500 text-[13px]">暂无记录。</div>';
    return;
  }
  list.innerHTML = rows.map((ev) => {
    const ok = String(ev.status || 'ok') === 'ok';
    const path = String(ev.path || '').trim();
    const kind = String(ev.kind || '');
    const actions = [];
    if (kind === 'annotate_export' && path) {
      actions.push(`<button type="button" class="px-2 py-1 rounded-md text-[11px] bg-emerald-600/15 border border-emerald-500/30 text-emerald-400" onclick="previewExportedDataset(${JSON.stringify(path)})">预览标注</button>`);
      actions.push(`<button type="button" class="px-2 py-1 rounded-md text-[11px] bg-violet-600/15 border border-violet-500/30 text-violet-300" onclick="loadExportedDatasetToWorkbench(${JSON.stringify(path)}, '')">载入</button>`);
    }
    if (kind === 'archive' && path) {
      actions.push(`<button type="button" class="px-2 py-1 rounded-md text-[11px] bg-blue-600/20 border border-blue-500/40 text-blue-400" onclick="loadArchiveToWorkbench(${JSON.stringify(path)}, ${JSON.stringify(ev.title || '')})">恢复</button>`);
    }
    if (path) {
      actions.push(`<button type="button" class="px-2 py-1 rounded-md text-[11px] bg-slate-800 border border-slate-700 text-slate-300" onclick="openHistoryPath(${JSON.stringify(path)})">打开</button>`);
    }
    return `
      <div class="theme-subpanel px-3.5 py-3 rounded-xl border border-slate-800 bg-[#0B0F17] flex gap-3 items-start">
        <div class="flex-1 min-w-0 space-y-1">
          <div class="flex items-center gap-2 flex-wrap">
            <span class="text-[10px] px-1.5 py-0.5 rounded border ${_historyKindTone(kind)}">${_historyKindLabel(kind)}</span>
            <span class="text-[10px] ${ok ? 'text-emerald-400' : 'text-rose-400'}">${ok ? '成功' : '失败'}</span>
            <span class="text-[11px] text-slate-500 ml-auto">${_formatHistoryTime(ev.created_at)}</span>
          </div>
          <div class="text-[13px] font-medium theme-text-main truncate">${_escHist(ev.title)}</div>
          ${ev.summary ? `<div class="text-[12px] text-slate-400 leading-relaxed break-words">${_escHist(ev.summary)}</div>` : ''}
          ${(ev.detail && ev.detail.task_id) ? `<div class="text-[10px] text-slate-500">任务 ${_escHist(ev.detail.task_id)}${ev.detail.task_name ? ' · ' + _escHist(ev.detail.task_name) : ''}</div>` : ''}
          ${path ? `<div class="text-[10px] font-mono text-slate-500 truncate" title="${_escHist(path)}">${_escHist(path)}</div>` : ''}
        </div>
        ${actions.length ? `<div class="flex flex-col gap-1.5 shrink-0">${actions.join('')}</div>` : ''}
      </div>`;
  }).join('');
}

function _escHist(s) {
  return String(s || '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function openHistoryPath(path) {
  const p = String(path || '').trim();
  if (!p) return;
  studioBridge(`studio://open-path?path=${encodeURIComponent(p)}`);
}
