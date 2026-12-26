/** Local SQLite history retrospective UI. */

let _historyFilter = 'all';
let _historyEvents = [];

function openHistoryModal() {
  const el = document.getElementById('historyModal');
  if (!el) return;
  el.classList.remove('hidden');
  requestHistoryList(_historyFilter);
}

function closeHistoryModal() {
  closeModal('historyModal');
}

function setHistoryFilter(kind) {
  _historyFilter = kind || 'all';
  ['all', 'annotate', 'train', 'deploy'].forEach((k) => {
    const btn = document.getElementById(`hist-flt-${k}`);
    if (!btn) return;
    btn.className = k === _historyFilter
      ? 'px-2.5 py-1 rounded-md bg-blue-600 text-white text-[12px] font-medium'
      : 'px-2.5 py-1 rounded-md text-slate-400 hover:text-blue-400 text-[12px]';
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
  if (kind === 'annotate_save') return '保存标注';
  if (kind === 'annotate_export') return '导出 YOLO';
  if (kind === 'train') return '训练';
  if (kind === 'deploy') return '部署';
  return kind || '事件';
}

function _historyKindTone(kind) {
  if (kind === 'annotate_save' || kind === 'annotate_export') return 'bg-emerald-500/15 text-emerald-400 border-emerald-500/30';
  if (kind === 'train') return 'bg-blue-500/15 text-blue-400 border-blue-500/30';
  if (kind === 'deploy') return 'bg-violet-500/15 text-violet-400 border-violet-500/30';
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
  if (!events.length) {
    list.innerHTML = '<div class="px-4 py-10 text-center text-slate-500 text-[13px]">暂无记录。保存标注、导出 YOLO、训练或部署后会出现在这里。</div>';
    return;
  }
  list.innerHTML = events.map((ev) => {
    const ok = String(ev.status || 'ok') === 'ok';
    const path = String(ev.path || '').trim();
    const pathBtn = path
      ? `<button type="button" class="shrink-0 px-2 py-1 rounded-md text-[11px] bg-slate-800 text-slate-300 hover:text-white hover:border-slate-500 border border-slate-700 transition" data-hist-path="${path.replace(/"/g, '&quot;')}" onclick="openHistoryPath(this.dataset.histPath)">打开目录</button>`
      : '';
    return `
      <div class="theme-subpanel px-3.5 py-3 rounded-xl border border-slate-800 bg-[#0B0F17] flex gap-3 items-start">
        <div class="flex-1 min-w-0 space-y-1">
          <div class="flex items-center gap-2 flex-wrap">
            <span class="text-[10px] px-1.5 py-0.5 rounded border ${_historyKindTone(ev.kind)}">${_historyKindLabel(ev.kind)}</span>
            <span class="text-[10px] ${ok ? 'text-emerald-400' : 'text-rose-400'}">${ok ? '成功' : '失败'}</span>
            <span class="text-[11px] text-slate-500 ml-auto">${_formatHistoryTime(ev.created_at)}</span>
          </div>
          <div class="text-[13px] font-medium theme-text-main truncate">${_escHist(ev.title)}</div>
          ${ev.summary ? `<div class="text-[12px] text-slate-400 leading-relaxed break-words">${_escHist(ev.summary)}</div>` : ''}
          ${path ? `<div class="text-[10px] font-mono text-slate-500 truncate" title="${_escHist(path)}">${_escHist(path)}</div>` : ''}
        </div>
        ${pathBtn}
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
