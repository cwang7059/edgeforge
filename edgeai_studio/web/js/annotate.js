/** EdgeAI Studio — 标注页：画布、框/多边形、缩略图、增强 */
// ================= 序列浏览 & 复制上一张 =================
function togglePlaySequence() {
  const btn = document.getElementById('playSeqBtn');
  if (playTimer) {
    clearInterval(playTimer);
    playTimer = null;
    btn.textContent = '▶ 播放';
  } else {
    btn.textContent = '⏸ 暂停';
    playTimer = setInterval(() => {
      if (currentIndex < frames.length - 1) selectFrame(currentIndex + 1);
      else selectFrame(0);
    }, 280);
  }
}

function copyPrevFrameBoxes() {
  if (currentIndex === 0) { showToast('当前已是第 1 张，没有上一张'); return; }
  const prevBoxes = frames[currentIndex - 1].boxes;
  if (prevBoxes.length === 0) { showToast('上一张没有标注框可复制'); return; }
  pushHistory();
  const cloned = prevBoxes.map((b, idx) => ({ ...b, id: Date.now() + idx, source: '复制上一张' }));
  frames[currentIndex].boxes.push(...cloned);
  selectedBoxId = cloned[0].id;
  renderAll();
  showToast(`已复制上一张的 ${cloned.length} 个标注框`);
}

// ================= 画框 / 多边形 / 折线与通用标注逻辑 =================
const toolHints = {
  select: '选择框 / 拖空白平移画布 (V)',
  draw: '画矩形框 (R)',
  polygon: '多边形分割 (P)',
  polyline: '折线段 (L)',
};
const shapeTypeName = { rect: '矩形', polygon: '多边形', polyline: '折线' };
function isRect(b) { return !b.type || b.type === 'rect'; }

/** Percent-space overlay (0–100) so thumb boxes match the main canvas. */
function thumbBoxesOverlayHtml(boxes, { stroke = 1.2 } = {}) {
  const list = Array.isArray(boxes) ? boxes : [];
  if (!list.length) return '';
  const shapes = list.map(b => {
    if (!b || b.visible === false) return '';
    const c = getAnnColor(b);
    if (isRect(b)) {
      return `<rect x="${b.x}" y="${b.y}" width="${b.w}" height="${b.h}" fill="${c}" fill-opacity="0.28" stroke="${c}" stroke-width="${stroke}" vector-effect="non-scaling-stroke"/>`;
    }
    if (!b.points?.length) return '';
    const pts = b.points.map(p => `${p.x},${p.y}`).join(' ');
    return b.type === 'polygon'
      ? `<polygon points="${pts}" fill="${c}" fill-opacity="0.28" stroke="${c}" stroke-width="${stroke}" vector-effect="non-scaling-stroke"/>`
      : `<polyline points="${pts}" fill="none" stroke="${c}" stroke-width="${stroke}" vector-effect="non-scaling-stroke"/>`;
  }).join('');
  if (!shapes) return '';
  return `<svg class="absolute inset-0 w-full h-full pointer-events-none" viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">${shapes}</svg>`;
}

function thumbMediaHtml(f, { stroke = 1.2 } = {}) {
  const overlay = thumbBoxesOverlayHtml(f.boxes, { stroke });
  if (f.imgUrl) {
    // object-fill + none: percent coords align with main-canvas percentages
    return `<img src="${f.imgUrl}" class="w-full h-full object-fill" draggable="false"/>${overlay}`;
  }
  return `<div class="w-full h-full bg-[#1e2022]"></div>${overlay}`;
}
function toolBtnClass(active) {
  return active
    ? 'w-8 h-8 rounded-lg bg-blue-600/20 text-blue-400 border border-blue-500/40 flex items-center justify-center'
    : 'w-8 h-8 rounded-lg hover:bg-slate-700/40 text-slate-400 flex items-center justify-center';
}

function setTool(tool) {
  if (tool !== currentTool) cancelPolyDraft();
  currentTool = tool;
  ['select', 'draw', 'polygon', 'polyline'].forEach(t => {
    const el = document.getElementById(`tool-${t}`);
    if (el) el.className = toolBtnClass(tool === t);
  });
  document.getElementById('imageCanvas').style.cursor = tool === 'select' ? 'default' : 'crosshair';
  document.getElementById('toolHintText').textContent = toolHints[tool] || tool;
  document.getElementById('polyHint').classList.toggle('hidden', tool !== 'polygon' && tool !== 'polyline');
}

function toggleAllBoxes() {
  hideAllBoxes = !hideAllBoxes;
  const btn = document.getElementById('hideBoxesBtn');
  if (btn) btn.textContent = hideAllBoxes ? '👁 显框' : '👁 隐框';
  renderBoxes();
}
let canvasPanX = 0;
let canvasPanY = 0;
let isPanningCanvas = false;
let panStartClientX = 0;
let panStartClientY = 0;
let panOriginX = 0;
let panOriginY = 0;
let spacePanHeld = false;
let spaceDidPan = false;

function applyCanvasTransform() {
  const stage = document.getElementById('canvasStage');
  if (!stage) return;
  stage.style.transform = `translate(${canvasPanX}px, ${canvasPanY}px) scale(${zoomLevel})`;
  const zl = document.getElementById('zoomLabel');
  if (zl) zl.textContent = `${Math.round(zoomLevel * 100)}%`;
}

function changeZoom(d) {
  zoomLevel = Math.min(3, Math.max(0.35, zoomLevel + d));
  applyCanvasTransform();
}

function resetZoom() {
  zoomLevel = 1;
  canvasPanX = 0;
  canvasPanY = 0;
  applyCanvasTransform();
  fitAnnotateCanvas();
}

function beginCanvasPan(e) {
  isPanningCanvas = true;
  spaceDidPan = !!spacePanHeld;
  panStartClientX = e.clientX;
  panStartClientY = e.clientY;
  panOriginX = canvasPanX;
  panOriginY = canvasPanY;
  const vp = document.getElementById('canvasViewport');
  if (vp) vp.style.cursor = 'grabbing';
  e.preventDefault();
}

function endCanvasPan() {
  if (!isPanningCanvas) return;
  isPanningCanvas = false;
  const vp = document.getElementById('canvasViewport');
  if (vp) vp.style.cursor = spacePanHeld ? 'grab' : '';
}

function _canStartCanvasPan(e, target) {
  if (e.button === 1) return true; // 中键
  if (e.button !== 0) return false;
  if (e.altKey || spacePanHeld) return true;
  // 选择工具：在空白处拖动画布
  if (currentTool !== 'select') return false;
  if (target && (target.closest('.bbox-item') || target.closest('.shape-hit') || target.closest('.bbox-handle'))) {
    return false;
  }
  return true;
}

/** 按原图比例把画布置为中间区最大直角矩形，避免 letterbox / 圆角裁切影响标注坐标 */
function fitAnnotateCanvas() {
  const viewport = document.getElementById('canvasViewport');
  const canvas = document.getElementById('imageCanvas');
  const img = document.getElementById('realCanvasImg');
  if (!viewport || !canvas) return;
  const maxW = Math.max(240, viewport.clientWidth - 32);
  const maxH = Math.max(200, viewport.clientHeight - 96);
  canvas.style.borderRadius = '0';
  canvas.style.maxWidth = 'none';
  canvas.style.maxHeight = 'none';
  const iw = img && !img.classList.contains('hidden') ? (img.naturalWidth || 0) : 0;
  const ih = img && !img.classList.contains('hidden') ? (img.naturalHeight || 0) : 0;
  if (iw > 0 && ih > 0) {
    const scale = Math.min(maxW / iw, maxH / ih);
    canvas.style.width = `${Math.max(1, Math.round(iw * scale))}px`;
    canvas.style.height = `${Math.max(1, Math.round(ih * scale))}px`;
    img.style.objectFit = 'fill';
    return;
  }
  // 空态：给一个较大的直角占位区
  const w = Math.min(maxW, Math.round(maxH * 4 / 3));
  const h = Math.min(maxH, Math.round(w * 3 / 4));
  canvas.style.width = `${w}px`;
  canvas.style.height = `${h}px`;
}

const imageCanvas = document.getElementById('imageCanvas');
const drawingPreview = document.getElementById('drawingPreview');
let isDrawing = false, startX = 0, startY = 0, isDraggingBox = false, dragBox = null, dragOffsetX = 0, dragOffsetY = 0;
let isResizingBox = false, resizeBox = null, resizeHandle = null, resizeStart = null;
let isDraggingVertex = false, vertexBox = null, vertexIndex = -1, selectedVertexIndex = -1;
const RESIZE_HANDLES = ['nw','n','ne','e','se','s','sw','w'];
const MIN_BOX_SIZE = 1.2;
let polyPoints = [], polyCursor = null;

function getPctCoords(e) {
  const rect = imageCanvas.getBoundingClientRect();
  return { x: Math.max(0, Math.min(100, ((e.clientX - rect.left) / rect.width) * 100)), y: Math.max(0, Math.min(100, ((e.clientY - rect.top) / rect.height) * 100)) };
}

function getLabelColor(name) { return labels.find(l => l.name === name)?.color || '#3b82f6'; }
/** 标签与颜色强绑定：对象色始终跟标签库走，不单独存一套 */
function getAnnColor(b) { return getLabelColor(b && b.label); }
function activeLabelColor() { return getLabelColor(activeLabel); }

function _normLabelColor(c) {
  return (typeof _normalizeHexColor === 'function')
    ? _normalizeHexColor(c, '#6366f1')
    : String(c || '#6366f1').toLowerCase();
}

/** 颜色互斥：返回占用该色的其它标签名；exceptName 自身可保留 */
function findLabelUsingColor(color, exceptName) {
  const hex = _normLabelColor(color);
  const hit = labels.find((l) => l && l.name !== exceptName && _normLabelColor(l.color) === hex);
  return hit ? hit.name : null;
}

function takenLabelColorMap(exceptName) {
  const map = {};
  labels.forEach((l) => {
    if (!l || l.name === exceptName) return;
    map[_normLabelColor(l.color)] = l.name;
  });
  return map;
}

function allocUniqueLabelColor(preferred, exceptName) {
  const pool = [
    ...(typeof _STUDIO_COLOR_SWATCHES !== 'undefined' ? _STUDIO_COLOR_SWATCHES : []),
    ...palette,
    '#e11d48', '#db2777', '#7c3aed', '#2563eb', '#0891b2', '#059669', '#ca8a04', '#ea580c',
  ];
  const pref = preferred ? _normLabelColor(preferred) : '';
  if (pref && !findLabelUsingColor(pref, exceptName)) return pref;
  for (const c of pool) {
    const hex = _normLabelColor(c);
    if (!findLabelUsingColor(hex, exceptName)) return hex;
  }
  // 色板用尽：生成可区分哈希色
  for (let i = 0; i < 64; i++) {
    const n = ((i * 9973) + (labels.length * 131) + 17) % 0xffffff;
    const cand = _normLabelColor(`#${n.toString(16).padStart(6, '0')}`);
    if (!findLabelUsingColor(cand, exceptName)) return cand;
  }
  return pref || _normLabelColor(palette[0]);
}

function applyLabelColor(name, color, { silent = false } = {}) {
  const lbl = labels.find((l) => l.name === name);
  if (!lbl) return false;
  const hex = _normLabelColor(color);
  const owner = findLabelUsingColor(hex, name);
  if (owner) {
    if (!silent) showToast(`颜色已被「${owner}」占用，请换一个`);
    return false;
  }
  lbl.color = hex;
  syncBoxesColorForLabel(name, hex);
  if (name === activeLabel) _syncActiveColorSwatch(hex);
  return true;
}

function syncBoxesColorForLabel(name, color) {
  const c = color || getLabelColor(name);
  frames.forEach((f) => {
    (f.boxes || []).forEach((b) => {
      if (b && b.label === name) b.color = c;
    });
  });
}

function syncAllBoxColorsFromLabels() {
  // 先消解标签库内的撞色，再写回框
  const seen = new Set();
  labels.forEach((l) => {
    if (!l) return;
    const key = _normLabelColor(l.color);
    if (key && seen.has(key)) {
      l.color = allocUniqueLabelColor(null, l.name);
    }
    seen.add(_normLabelColor(l.color));
  });
  frames.forEach((f) => {
    (f.boxes || []).forEach((b) => {
      if (!b || !b.label) return;
      ensureLabelInLibrary(b.label, b.color);
      b.color = getLabelColor(b.label);
    });
  });
}

function _syncActiveColorSwatch(color) {
  const picker = document.getElementById('activeColorPicker');
  if (!picker) return;
  picker.style.background = color;
  if ('value' in picker) picker.value = color;
}

function setActiveLabelColor(color) {
  if (!activeLabel) return;
  if (!applyLabelColor(activeLabel, color)) return;
  renderAll();
}

function setLabelColor(idx, color) {
  if (!labels[idx]) return;
  if (!applyLabelColor(labels[idx].name, color)) return;
  renderAll();
}

function renderColorPalette() {
  // 左侧色板已移除：颜色与标签强绑定，改色走标签库 / 当前色块弹窗
}

function cancelPolyDraft() {
  polyPoints = [];
  polyCursor = null;
  document.getElementById('polyDraft').classList.add('hidden');
  document.getElementById('polyDraft').innerHTML = '';
}

function updatePolyDraft() {
  const draft = document.getElementById('polyDraft');
  const color = activeLabelColor();
  if (!polyPoints.length) { draft.classList.add('hidden'); draft.innerHTML = ''; return; }
  draft.classList.remove('hidden');
  const live = polyCursor ? [...polyPoints, polyCursor] : polyPoints;
  const pts = live.map(p => `${p.x.toFixed(2)},${p.y.toFixed(2)}`).join(' ');
  const closeHint = currentTool === 'polygon' && polyPoints.length >= 3
    ? `<circle cx="${polyPoints[0].x}" cy="${polyPoints[0].y}" r="1.2" fill="none" stroke="#fff" stroke-width="0.4" stroke-dasharray="0.6 0.4"/>`
    : '';
  draft.innerHTML = `
    <polyline points="${pts}" fill="none" stroke="${color}" stroke-width="0.6" stroke-dasharray="1.2 0.8" vector-effect="non-scaling-stroke"/>
    ${currentTool === 'polygon' && live.length >= 3 ? `<polygon points="${pts}" fill="${color}" fill-opacity="0.12" stroke="none"/>` : ''}
    ${polyPoints.map(p => `<circle cx="${p.x}" cy="${p.y}" r="0.9" fill="${color}" stroke="#fff" stroke-width="0.25"/>`).join('')}
    ${closeHint}`;
}

function finishPolyDraft() {
  const minPts = currentTool === 'polygon' ? 3 : 2;
  if (polyPoints.length < minPts) { showToast(currentTool === 'polygon' ? '多边形至少需要 3 个点' : '折线至少需要 2 个点'); return; }
  pushHistory();
  const color = activeLabelColor();
  const nb = {
    id: Date.now(),
    type: currentTool === 'polygon' ? 'polygon' : 'polyline',
    label: activeLabel,
    color,
    conf: null,
    points: polyPoints.map(p => ({ x: Number(p.x.toFixed(2)), y: Number(p.y.toFixed(2)) })),
    visible: true,
    source: '人工绘制'
  };
  frames[currentIndex].boxes.push(nb);
  selectedBoxId = nb.id;
  cancelPolyDraft();
  renderAll();
  showToast(currentTool === 'polygon' ? '已添加多边形分割' : '已添加折线段');
}

function addPolyPoint(p) {
  if (currentTool === 'polygon' && polyPoints.length >= 3) {
    const first = polyPoints[0];
    const dist = Math.hypot(p.x - first.x, p.y - first.y);
    if (dist < 2.5) { finishPolyDraft(); return; }
  }
  polyPoints.push({ x: p.x, y: p.y });
  updatePolyDraft();
}

imageCanvas.addEventListener('mousedown', (e) => {
  if (_canStartCanvasPan(e, e.target)) {
    beginCanvasPan(e);
    return;
  }
  if (e.target.closest('.bbox-item') || e.target.closest('.shape-hit')) return;
  if (currentTool !== 'select' && !ensureCanAnnotate()) return;
  const p = getPctCoords(e);
  if (currentTool === 'draw') {
  isDrawing = true; startX = p.x; startY = p.y;
  drawingPreview.style.left = `${startX}%`; drawingPreview.style.top = `${startY}%`;
  drawingPreview.style.width = '0%'; drawingPreview.style.height = '0%';
  drawingPreview.classList.remove('hidden');
  } else if (currentTool === 'polygon' || currentTool === 'polyline') {
    if (e.detail > 1) return;
    addPolyPoint(p);
  }
});

(function _bindCanvasViewportPan() {
  const vp = document.getElementById('canvasViewport');
  if (!vp) return;
  vp.addEventListener('mousedown', (e) => {
    // 点在画布外的视口空白处也可平移
    if (e.target === imageCanvas || imageCanvas.contains(e.target)) return;
    if (!_canStartCanvasPan(e, e.target)) return;
    beginCanvasPan(e);
  });
  vp.addEventListener('auxclick', (e) => {
    if (e.button === 1) e.preventDefault(); // 避免中键自动滚动
  });
})();

imageCanvas.addEventListener('dblclick', (e) => {
  if (currentTool !== 'polygon' && currentTool !== 'polyline') return;
  e.preventDefault();
  finishPolyDraft();
});

window.addEventListener('mousemove', (e) => {
  if (isPanningCanvas) {
    canvasPanX = panOriginX + (e.clientX - panStartClientX);
    canvasPanY = panOriginY + (e.clientY - panStartClientY);
    if (Math.abs(e.clientX - panStartClientX) > 2 || Math.abs(e.clientY - panStartClientY) > 2) {
      spaceDidPan = spaceDidPan || spacePanHeld;
    }
    applyCanvasTransform();
    return;
  }
  if (isDrawing) {
    const p = getPctCoords(e);
    drawingPreview.style.left = `${Math.min(startX, p.x)}%`; drawingPreview.style.top = `${Math.min(startY, p.y)}%`;
    drawingPreview.style.width = `${Math.abs(p.x - startX)}%`; drawingPreview.style.height = `${Math.abs(p.y - startY)}%`;
  } else if (isDraggingVertex && vertexBox?.points?.[vertexIndex]) {
    const p = getPctCoords(e);
    vertexBox.points[vertexIndex] = { x: Number(p.x.toFixed(2)), y: Number(p.y.toFixed(2)) };
    if (vertexBox.source === 'JSON' || vertexBox.source === 'AI预标') vertexBox.source = '人工调整';
    vertexBox.conf = null;
    syncPolyDom(vertexBox);
  } else if (isResizingBox && resizeBox && resizeStart) {
    applyRectResize(getPctCoords(e));
    syncRectDom(resizeBox);
  } else if (isDraggingBox && dragBox && isRect(dragBox)) {
    const p = getPctCoords(e);
    dragBox.x = Math.max(0, Math.min(100 - dragBox.w, p.x - dragOffsetX));
    dragBox.y = Math.max(0, Math.min(100 - dragBox.h, p.y - dragOffsetY));
    syncRectDom(dragBox);
  } else if ((currentTool === 'polygon' || currentTool === 'polyline') && polyPoints.length) {
    polyCursor = getPctCoords(e);
    updatePolyDraft();
  }
});

window.addEventListener('mouseup', (e) => {
  if (isPanningCanvas) {
    endCanvasPan();
    return;
  }
  if (isDrawing) {
    isDrawing = false; drawingPreview.classList.add('hidden');
    const p = getPctCoords(e);
    const w = Math.abs(p.x - startX), h = Math.abs(p.y - startY);
    if (w > 2 && h > 2) {
      pushHistory();
      const nb = {
        id: Date.now(), type: 'rect', label: activeLabel, color: activeLabelColor(), conf: null,
        x: Number(Math.min(startX, p.x).toFixed(1)), y: Number(Math.min(startY, p.y).toFixed(1)),
        w: Number(w.toFixed(1)), h: Number(h.toFixed(1)), visible: true, source: '人工绘制'
      };
      frames[currentIndex].boxes.push(nb);
      selectedBoxId = nb.id;
      renderAll();
    }
  }
  if (isDraggingVertex) {
    selectedVertexIndex = vertexIndex;
    isDraggingVertex = false; vertexBox = null; vertexIndex = -1;
    renderAll();
  }
  if (isResizingBox) {
    isResizingBox = false; resizeBox = null; resizeHandle = null; resizeStart = null;
    renderAll();
  }
  if (isDraggingBox) { isDraggingBox = false; dragBox = null; renderThumbs(); }
});

function pushHistory() {
  if (!frames.length) return;
  historyStack.push(JSON.stringify(frames[currentIndex].boxes));
  if (historyStack.length > 20) historyStack.shift();
}
function undoAction() {
  if (polyPoints.length) { cancelPolyDraft(); return; }
  if (isResizingBox || isDraggingBox || isDraggingVertex) {
    isResizingBox = false; resizeBox = null; resizeHandle = null; resizeStart = null;
    isDraggingBox = false; dragBox = null;
    isDraggingVertex = false; vertexBox = null; vertexIndex = -1;
  }
  if (!historyStack.length) return;
  frames[currentIndex].boxes = JSON.parse(historyStack.pop());
  renderAll();
}
function deleteSelectedBox() {
  if (deleteSelectedVertex()) return;
  const f = frames[currentIndex];
  if (!f) return;
  if (!selectedBoxId && f.boxes.length) selectedBoxId = f.boxes[f.boxes.length - 1].id;
  if (!selectedBoxId) return;
  pushHistory();
  f.boxes = f.boxes.filter(b => b.id !== selectedBoxId);
  selectedBoxId = f.boxes[0]?.id || null;
  selectedVertexIndex = -1;
  renderAll();
}

function shapeVisible(b) {
  const lblObj = labels.find(l => l.name === b.label);
  const minConf = Number(document.getElementById('confSlider').value);
  return b.visible && !(lblObj && !lblObj.visible) && !(b.conf !== null && b.conf < minConf);
}

function renderBoxes() {
  const layer = document.getElementById('boxesLayer');
  const shapes = document.getElementById('shapesLayer');
  if (hideAllBoxes || !frames.length) { layer.innerHTML = ''; shapes.innerHTML = ''; return; }
  const opacity = Number(document.getElementById('opacitySlider').value);
  const browsing = !!labelBrowseName;

  layer.innerHTML = frames[currentIndex].boxes.filter(isRect).map(b => {
    if (!shapeVisible(b)) return '';
    const color = getAnnColor(b);
    const selected = b.id === selectedBoxId;
    const focus = browsing && b.label === labelBrowseName;
    const dim = browsing && !focus;
    const fillA = dim ? Math.max(0.04, opacity * 0.25) : opacity;
    const hexOpacity = Math.round(fillA * 255).toString(16).padStart(2, '0');
    const handles = selected
      ? RESIZE_HANDLES.map(h => `<div class="bbox-handle ${h}" onmousedown="startResizeBox(event, ${b.id}, '${h}')"></div>`).join('')
      : '';
    const ring = selected ? 'ring-2 ring-white z-10' : (focus ? 'ring-1 ring-amber-300/80 z-[5]' : '');
    return `
      <div data-box-id="${b.id}" onmousedown="startDragBox(event, ${b.id})" class="bbox-item absolute cursor-move ${ring}"
           style="left:${b.x}%; top:${b.y}%; width:${b.w}%; height:${b.h}%; border: 2px solid ${color}; background-color: ${color}${hexOpacity};${dim ? ' opacity:0.28;' : ''}">
        <div class="absolute -top-5 -left-0.5 px-1.5 py-0.2 rounded-t text-[10px] font-medium text-white flex items-center gap-1 whitespace-nowrap cursor-pointer" style="background:${color}"
             title="双击改名称" onmousedown="event.stopPropagation()" ondblclick="event.stopPropagation(); renameBoxLabel(${b.id})">
          <span>${_escapeHtml(b.conf ? `${b.label} · ${b.conf}` : b.label)}</span>
          <span class="text-[8px] bg-black/25 px-1 rounded">${_escapeHtml(b.source || '')}</span>
        </div>
        ${handles}
      </div>`;
  }).join('');

  shapes.innerHTML = frames[currentIndex].boxes.filter(b => b.type === 'polygon' || b.type === 'polyline').map(b => {
    if (!shapeVisible(b) || !b.points?.length) return '';
    const color = getAnnColor(b);
    const isSel = b.id === selectedBoxId;
    const focus = browsing && b.label === labelBrowseName;
    const dim = browsing && !focus;
    const fillOp = dim ? Math.max(0.04, opacity * 0.25) : opacity;
    const pts = b.points.map(p => `${p.x},${p.y}`).join(' ');
    const stroke = isSel
      ? 'stroke-width="0.9" stroke="#fff" stroke-dasharray="1.2 0.6"'
      : focus
        ? `stroke-width="0.75" stroke="${color}"`
        : `stroke-width="0.55" stroke="${color}"`;
    const labelPt = b.points[0];
    const vertices = b.points.map((p, i) => {
      if (isSel) {
        const active = selectedVertexIndex === i;
        return `<circle class="poly-vertex" data-vi="${i}" cx="${p.x}" cy="${p.y}" r="${active ? 1.7 : 1.45}" fill="${active ? color : '#fff'}" stroke="${active ? '#fff' : color}" stroke-width="0.5" style="cursor:move;pointer-events:auto" onmousedown="startDragVertex(event, ${b.id}, ${i})"/>`;
      }
      if (b.type === 'polyline') {
        return `<circle cx="${p.x}" cy="${p.y}" r="0.7" fill="${color}" stroke="#fff" stroke-width="0.2" pointer-events="none"/>`;
      }
      return '';
    }).join('');
    const body = b.type === 'polygon'
      ? `<polygon points="${pts}" fill="${color}" fill-opacity="${fillOp}" ${stroke} vector-effect="non-scaling-stroke" style="cursor:pointer" onmousedown="selectShape(${b.id})" ondblclick="insertPolyVertex(event, ${b.id})"/>`
      : `<polyline points="${pts}" fill="none" stroke="${isSel ? '#fff' : color}" stroke-width="${isSel ? 0.9 : 0.55}" ${isSel ? 'stroke-dasharray="1.2 0.6"' : ''} vector-effect="non-scaling-stroke" style="cursor:pointer;pointer-events:stroke" onmousedown="selectShape(${b.id})" ondblclick="insertPolyVertex(event, ${b.id})"/>`;
    return `<g class="shape-hit" data-box-id="${b.id}" style="pointer-events:auto;${dim ? 'opacity:0.28' : ''}">
      ${body}
      ${vertices}
      <text x="${labelPt.x}" y="${Math.max(2, labelPt.y - 1.5)}" fill="#fff" font-size="2.2" style="paint-order:stroke;stroke:${color};stroke-width:0.6px;pointer-events:none">${b.label}</text>
    </g>`;
  }).join('');
}

function selectShape(id) {
  if (isDraggingVertex) return;
  selectedBoxId = id;
  selectedVertexIndex = -1;
  if (labelBrowseName) {
    refreshLabelBrowseInstances();
    const idx = labelBrowseInst.findIndex((x) => x.fi === currentIndex && x.id === id);
    if (idx >= 0) labelBrowseIdx = idx;
  }
  renderBoxes();
  renderObjectsList();
  syncLabelBrowseBar();
}

function syncPolyDom(box) {
  if (!box?.points?.length) return;
  const g = document.querySelector(`g[data-box-id="${box.id}"]`);
  if (!g) return;
  const pts = box.points.map(p => `${p.x},${p.y}`).join(' ');
  const shape = g.querySelector('polygon, polyline');
  if (shape) shape.setAttribute('points', pts);
  g.querySelectorAll('circle.poly-vertex').forEach((c, i) => {
    const pt = box.points[i];
    if (!pt) return;
    c.setAttribute('cx', pt.x);
    c.setAttribute('cy', pt.y);
  });
  const text = g.querySelector('text');
  if (text && box.points[0]) {
    text.setAttribute('x', box.points[0].x);
    text.setAttribute('y', Math.max(2, box.points[0].y - 1.5));
  }
}

function startDragVertex(e, boxId, idx) {
  e.stopPropagation();
  e.preventDefault();
  const box = frames[currentIndex]?.boxes.find(b => b.id === boxId);
  if (!box?.points?.[idx]) return;
  const needSelect = selectedBoxId !== boxId || selectedVertexIndex !== idx;
  selectedBoxId = boxId;
  selectedVertexIndex = idx;
  if (needSelect) { renderBoxes(); renderObjectsList(); }
  pushHistory();
  isDraggingVertex = true;
  vertexBox = box;
  vertexIndex = idx;
}

function insertPolyVertex(e, boxId) {
  e.stopPropagation();
  e.preventDefault();
  const box = frames[currentIndex]?.boxes.find(b => b.id === boxId);
  if (!box?.points?.length || (box.type !== 'polygon' && box.type !== 'polyline')) return;
  const p = getPctCoords(e);
  let bestI = 0, bestD = Infinity;
  const n = box.points.length;
  const segs = box.type === 'polygon' ? n : n - 1;
  for (let i = 0; i < segs; i++) {
    const a = box.points[i], bpt = box.points[(i + 1) % n];
    const d = distToSegment(p, a, bpt);
    if (d < bestD) { bestD = d; bestI = i; }
  }
  if (bestD > 4) return;
  pushHistory();
  box.points.splice(bestI + 1, 0, { x: Number(p.x.toFixed(2)), y: Number(p.y.toFixed(2)) });
  if (box.source === 'JSON' || box.source === 'AI预标') box.source = '人工调整';
  box.conf = null;
  selectedBoxId = boxId;
  renderAll();
  showToast('已插入顶点');
}

function distToSegment(p, a, b) {
  const dx = b.x - a.x, dy = b.y - a.y;
  const len2 = dx * dx + dy * dy;
  if (!len2) return Math.hypot(p.x - a.x, p.y - a.y);
  let t = ((p.x - a.x) * dx + (p.y - a.y) * dy) / len2;
  t = Math.max(0, Math.min(1, t));
  return Math.hypot(p.x - (a.x + t * dx), p.y - (a.y + t * dy));
}

function deleteSelectedVertex() {
  const idx = selectedVertexIndex;
  const box = frames[currentIndex]?.boxes.find(b => b.id === selectedBoxId);
  if (!box?.points || (box.type !== 'polygon' && box.type !== 'polyline')) return false;
  if (idx < 0 || !box.points[idx]) return false;
  const minPts = box.type === 'polygon' ? 3 : 2;
  if (box.points.length <= minPts) { showToast(box.type === 'polygon' ? '多边形至少保留 3 个点' : '折线至少保留 2 个点'); return true; }
  pushHistory();
  box.points.splice(idx, 1);
  selectedVertexIndex = -1;
  vertexIndex = -1;
  if (box.source === 'JSON' || box.source === 'AI预标') box.source = '人工调整';
  renderAll();
  return true;
}

function syncRectDom(box) {
  if (!box) return;
  const el = document.querySelector(`.bbox-item[data-box-id="${box.id}"]`);
  if (!el) return;
  el.style.left = `${box.x}%`;
  el.style.top = `${box.y}%`;
  el.style.width = `${box.w}%`;
  el.style.height = `${box.h}%`;
}

function _syncBrowseCursorToSelection() {
  if (!labelBrowseName) return;
  refreshLabelBrowseInstances();
  const idx = labelBrowseInst.findIndex((x) => x.fi === currentIndex && x.id === selectedBoxId);
  if (idx >= 0) labelBrowseIdx = idx;
  syncLabelBrowseBar();
}

function startDragBox(e, boxId) {
  if (e.target.classList.contains('bbox-handle')) return;
  e.stopPropagation();
  const box = frames[currentIndex].boxes.find(b => b.id === boxId);
  if (!box || !isRect(box)) return;
  const needSelect = selectedBoxId !== boxId;
  selectedBoxId = boxId;
  selectedVertexIndex = -1;
  if (needSelect) { renderBoxes(); renderObjectsList(); _syncBrowseCursorToSelection(); }
  else renderObjectsList();
  pushHistory();
  const p = getPctCoords(e);
  isDraggingBox = true; dragBox = box; dragOffsetX = p.x - box.x; dragOffsetY = p.y - box.y;
}

function startResizeBox(e, boxId, handle) {
  e.stopPropagation(); e.preventDefault();
  const box = frames[currentIndex]?.boxes.find(b => b.id === boxId);
  if (!box || !isRect(box)) return;
  const needSelect = selectedBoxId !== boxId;
  selectedBoxId = boxId;
  if (needSelect) { renderBoxes(); renderObjectsList(); _syncBrowseCursorToSelection(); }
  pushHistory();
  isResizingBox = true;
  resizeBox = box;
  resizeHandle = handle;
  resizeStart = {
    x: box.x, y: box.y, w: box.w, h: box.h,
    pointer: getPctCoords(e)
  };
}

function applyRectResize(p) {
  if (!resizeBox || !resizeStart || !resizeHandle) return;
  const s = resizeStart;
  let left = s.x, top = s.y, right = s.x + s.w, bottom = s.y + s.h;
  const h = resizeHandle;
  if (h.includes('w')) left = Math.max(0, Math.min(right - MIN_BOX_SIZE, p.x));
  if (h.includes('e')) right = Math.min(100, Math.max(left + MIN_BOX_SIZE, p.x));
  if (h.includes('n')) top = Math.max(0, Math.min(bottom - MIN_BOX_SIZE, p.y));
  if (h.includes('s')) bottom = Math.min(100, Math.max(top + MIN_BOX_SIZE, p.y));
  resizeBox.x = Number(left.toFixed(2));
  resizeBox.y = Number(top.toFixed(2));
  resizeBox.w = Number((right - left).toFixed(2));
  resizeBox.h = Number((bottom - top).toFixed(2));
  if (resizeBox.source === 'JSON' || resizeBox.source === 'AI预标') resizeBox.source = '人工调整';
  resizeBox.conf = null;
}

function ensureLabelInLibrary(name, color) {
  const n = String(name || '').trim();
  if (!n) return null;
  let lbl = labels.find((l) => l.name === n);
  if (!lbl) {
    // 新建时分配互斥色：优先 preferred，冲突则自动换色
    const unique = allocUniqueLabelColor(color || palette[labels.length % palette.length], n);
    lbl = { name: n, color: unique, visible: true };
    labels.push(lbl);
  }
  // 已有标签：不覆盖库内颜色，保证强绑定以标签库为准
  return lbl;
}

function changeBoxLabel(id, lbl) {
  const name = String(lbl || '').trim();
  if (!name) return;
  pushHistory();
  const b = frames[currentIndex]?.boxes?.find((x) => x.id === id);
  if (!b) return;
  const prevLabel = b.label;
  ensureLabelInLibrary(name);
  b.label = name;
  b.color = getLabelColor(name);
  b.source = '人工确认';
  b.conf = null;
  if (labelBrowseName && prevLabel === labelBrowseName && name !== labelBrowseName) {
    refreshLabelBrowseInstances();
    if (!labelBrowseInst.length) {
      const gone = labelBrowseName;
      labelBrowseName = null;
      labelBrowseInst = [];
      labelBrowseIdx = -1;
      renderAll();
      showToast(`「${gone}」已无实例，已退出按类查看`);
      return;
    }
    labelBrowseIdx = Math.min(Math.max(0, labelBrowseIdx), labelBrowseInst.length - 1);
    const hit = labelBrowseInst[labelBrowseIdx];
    if (hit) {
      selectFrame(hit.fi, hit.id);
      return;
    }
  } else if (labelBrowseName) {
    refreshLabelBrowseInstances();
    const idx = labelBrowseInst.findIndex((x) => x.fi === currentIndex && x.id === id);
    if (idx >= 0) labelBrowseIdx = idx;
  }
  renderAll();
}

async function renameBoxLabel(id) {
  const b = frames[currentIndex]?.boxes?.find((x) => x.id === id);
  if (!b) return;
  const next = await studioPrompt('修改该对象的标签名：', b.label || '', { title: '重命名对象标签' });
  if (next == null) return;
  const name = String(next).trim();
  if (!name || name === b.label) return;
  changeBoxLabel(id, name);
  showToast(`已改为：${name}`);
}

async function pickAnnColor(id) {
  const b = frames[currentIndex]?.boxes?.find((x) => x.id === id);
  if (!b || !b.label) return;
  // 改对象色 = 改其标签色，同类全部同步；其它标签色互斥
  const color = await studioPickColor(getLabelColor(b.label), {
    title: `标签颜色 · ${b.label}`,
    takenMap: takenLabelColorMap(b.label),
  });
  if (!color) return;
  setAnnColor(id, color);
}

async function pickLabelColor(idx) {
  if (!labels[idx]) return;
  const name = labels[idx].name;
  const color = await studioPickColor(labels[idx].color, {
    title: `标签颜色 · ${name}`,
    takenMap: takenLabelColorMap(name),
  });
  if (!color) return;
  setLabelColor(idx, color);
}

async function pickActiveLabelColor() {
  if (!activeLabel) { showToast('请先选择标签'); return; }
  const color = await studioPickColor(activeLabelColor(), {
    title: `标签颜色 · ${activeLabel}`,
    takenMap: takenLabelColorMap(activeLabel),
  });
  if (!color) return;
  setActiveLabelColor(color);
}

async function pickNewLabelColor() {
  const el = document.getElementById('newLabelColor');
  const cur = el?.dataset?.color || el?.value || '#06b6d4';
  const color = await studioPickColor(cur, {
    title: '新标签颜色',
    takenMap: takenLabelColorMap(null),
  });
  if (!color) return;
  const unique = allocUniqueLabelColor(color, null);
  if (unique !== _normLabelColor(color)) showToast('该色已被占用，已自动换成空闲色');
  if (el) {
    el.dataset.color = unique;
    el.value = unique;
    el.style.background = unique;
  }
  const swatch = document.getElementById('newLabelColorSwatch');
  if (swatch) swatch.style.background = unique;
}

function toggleBoxVis(id) { const b = frames[currentIndex].boxes.find(x => x.id === id); if (b) b.visible = !b.visible; renderAll(); }
function removeBox(id) {
  pushHistory();
  frames[currentIndex].boxes = frames[currentIndex].boxes.filter(x => x.id !== id);
  if (selectedBoxId === id) selectedBoxId = frames[currentIndex].boxes[0]?.id || null;
  if (labelBrowseName) {
    refreshLabelBrowseInstances();
    if (!labelBrowseInst.length) {
      const gone = labelBrowseName;
      labelBrowseName = null;
      labelBrowseInst = [];
      labelBrowseIdx = -1;
      renderAll();
      showToast(`「${gone}」已无实例，已退出按类查看`);
      return;
    }
    labelBrowseIdx = Math.min(Math.max(0, labelBrowseIdx), labelBrowseInst.length - 1);
  }
  renderAll();
}

function _boxLabelOptionsHtml(current) {
  const names = [...new Set([
    ...labels.map((l) => l.name),
    ...(current ? [current] : []),
  ].filter(Boolean))];
  return names.map((n) =>
    `<option value="${_escapeHtml(n)}"${n === current ? ' selected' : ''}>${_escapeHtml(n)}</option>`
  ).join('');
}

function renderObjectsList() {
  const f = frames[currentIndex];
  const hint = document.getElementById('objectsListHint');
  if (!f) {
    document.getElementById('objCountBadge').textContent = '0';
    document.getElementById('objectsList').innerHTML = `<div class="text-center py-6 text-slate-500">暂无样本，请先导入图片或文件夹</div>`;
    if (hint) hint.textContent = '下拉切换类别；颜色与标签强绑定且互斥；✎ 可改名称';
    return;
  }
  let list = f.boxes.slice();
  if (labelBrowseName) {
    list = [
      ...list.filter((b) => b.label === labelBrowseName),
      ...list.filter((b) => b.label !== labelBrowseName),
    ];
    const nFocus = f.boxes.filter((b) => b.label === labelBrowseName).length;
    if (hint) {
      hint.innerHTML = `按类查看「<span class="text-amber-300">${_escapeHtml(labelBrowseName)}</span>」· 本帧 ${nFocus} 个 · 顶部条可改类 · <kbd class="font-mono text-[10px]">J/K</kbd> 跳转`;
    }
  } else if (hint) {
    hint.textContent = '下拉切换类别；颜色与标签强绑定且互斥；✎ 可改名称';
  }
  document.getElementById('objCountBadge').textContent = f.boxes.length;
  document.getElementById('objectsList').innerHTML = list.length ? list.map(b => {
    const focus = labelBrowseName && b.label === labelBrowseName;
    const selected = b.id === selectedBoxId;
    const border = selected
      ? 'border-blue-500 bg-blue-500/10'
      : focus
        ? 'border-amber-500/50 bg-amber-500/5'
        : 'border-slate-800 bg-[#0B0F17]';
    return `
    <div onclick="selectedBoxId=${b.id}; renderBoxes(); renderObjectsList(); syncLabelBrowseBar();" class="theme-subpanel p-2.5 rounded-lg border space-y-2 cursor-pointer ${border}">
      <div class="flex items-center justify-between gap-2">
        <div class="flex items-center gap-2 min-w-0">
          <span class="w-2.5 h-2.5 rounded-sm shrink-0" style="background:${getAnnColor(b)}"></span>
          <div class="min-w-0">
            <div class="font-medium truncate">${_escapeHtml(b.label)} <span class="text-[10px] text-slate-500">${shapeTypeName[b.type || 'rect'] || ''}</span>${focus ? ' <span class="text-[10px] text-amber-400">此类</span>' : ''}</div>
            <div class="text-[10px] text-slate-400">${_escapeHtml(b.source || '')}${b.conf != null ? ` · ${b.conf}` : ''}</div>
          </div>
        </div>
        <div class="flex gap-0.5 items-center shrink-0" onclick="event.stopPropagation()">
          <button type="button" onclick="pickAnnColor(${b.id})" class="w-5 h-5 rounded border border-slate-600 shrink-0" style="background:${getAnnColor(b)}" title="改标签颜色（同类共用）"></button>
          <button type="button" onclick="renameBoxLabel(${b.id})" class="px-1.5 py-0.5 rounded text-slate-400 hover:text-blue-300 hover:bg-slate-700/50" title="改名称">✎</button>
          <button type="button" onclick="toggleBoxVis(${b.id})" class="px-1.5 py-0.5 rounded text-slate-400 hover:text-white hover:bg-slate-700/50" title="显隐">${b.visible === false ? '🚫' : '👁'}</button>
          <button type="button" onclick="removeBox(${b.id})" class="px-1.5 py-0.5 rounded text-rose-400 hover:bg-rose-500/10" title="删除">✕</button>
        </div>
      </div>
      <div onclick="event.stopPropagation()" class="flex items-center gap-1.5">
        <span class="text-[10px] text-slate-500 shrink-0">类别</span>
        <select onchange="changeBoxLabel(${b.id}, this.value)" class="theme-subpanel flex-1 min-w-0 bg-[#0B0F17] border ${selected || focus ? 'border-amber-500/50' : 'border-slate-700'} rounded-md px-1.5 py-1 text-[11px] text-slate-200 focus:outline-none focus:border-blue-500" title="切换到标签库中的类别">
          ${_boxLabelOptionsHtml(b.label)}
        </select>
      </div>
    </div>`;
  }).join('') : `<div class="text-center py-6 text-slate-500">当前帧暂无标注；可用矩形 / 多边形 / 折线绘制，或按 C 复制上一帧</div>`;
}

function setAnnColor(id, color) {
  const b = frames[currentIndex]?.boxes?.find((x) => x.id === id);
  if (!b || !b.label) return;
  pushHistory();
  ensureLabelInLibrary(b.label);
  if (!applyLabelColor(b.label, color)) return;
  renderAll();
}

function _escapeHtml(s) {
  return String(s ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function countBoxesWithLabel(name) {
  let n = 0;
  frames.forEach((f) => {
    (f.boxes || []).forEach((b) => { if (b && b.label === name) n += 1; });
  });
  return n;
}

function usedLabelNames() {
  const set = new Set();
  frames.forEach((f) => {
    (f.boxes || []).forEach((b) => { if (b && b.label) set.add(b.label); });
  });
  return set;
}

function renameBoxesLabel(oldName, newName) {
  frames.forEach((f) => {
    (f.boxes || []).forEach((b) => {
      if (b && b.label === oldName) b.label = newName;
    });
  });
}

function removeBoxesWithLabel(name) {
  let removed = 0;
  frames.forEach((f) => {
    const before = (f.boxes || []).length;
    f.boxes = (f.boxes || []).filter((b) => b && b.label !== name);
    removed += before - f.boxes.length;
  });
  if (selectedBoxId != null) {
    const cur = frames[currentIndex]?.boxes || [];
    if (!cur.some((b) => b.id === selectedBoxId)) selectedBoxId = cur[0]?.id || null;
  }
  return removed;
}

/** 按类查看：过滤含该类的帧，并在实例间跳转 */
let labelBrowseName = null;
let labelBrowseInst = [];
let labelBrowseIdx = -1;

function frameHasLabel(f, name) {
  return !!(f && name && (f.boxes || []).some((b) => b && b.label === name));
}

function collectLabelInstances(name) {
  const out = [];
  if (!name) return out;
  frames.forEach((f, fi) => {
    (f.boxes || []).forEach((b) => {
      if (b && b.label === name) out.push({ fi, id: b.id });
    });
  });
  return out;
}

function refreshLabelBrowseInstances() {
  if (!labelBrowseName) {
    labelBrowseInst = [];
    labelBrowseIdx = -1;
    return;
  }
  const prev = labelBrowseIdx >= 0 ? labelBrowseInst[labelBrowseIdx] : null;
  labelBrowseInst = collectLabelInstances(labelBrowseName);
  if (!labelBrowseInst.length) {
    labelBrowseIdx = -1;
    return;
  }
  if (prev) {
    const same = labelBrowseInst.findIndex((x) => x.fi === prev.fi && x.id === prev.id);
    if (same >= 0) { labelBrowseIdx = same; return; }
  }
  const onSel = labelBrowseInst.findIndex((x) => x.fi === currentIndex && x.id === selectedBoxId);
  if (onSel >= 0) { labelBrowseIdx = onSel; return; }
  const onFrame = labelBrowseInst.findIndex((x) => x.fi === currentIndex);
  labelBrowseIdx = onFrame >= 0 ? onFrame : Math.min(Math.max(0, labelBrowseIdx), labelBrowseInst.length - 1);
}

function syncLabelBrowseBar() {
  const bar = document.getElementById('labelBrowseBar');
  const filmHint = document.getElementById('labelBrowseFilmHint');
  if (!bar) return;
  if (!labelBrowseName) {
    bar.classList.add('hidden');
    if (filmHint) filmHint.classList.add('hidden');
    return;
  }
  refreshLabelBrowseInstances();
  bar.classList.remove('hidden');
  if (filmHint) filmHint.classList.remove('hidden');
  const color = getLabelColor(labelBrowseName);
  const swatch = document.getElementById('labelBrowseSwatch');
  const title = document.getElementById('labelBrowseTitle');
  const pos = document.getElementById('labelBrowsePos');
  if (swatch) swatch.style.background = color;
  if (title) title.textContent = labelBrowseName;
  if (pos) {
    pos.textContent = labelBrowseInst.length
      ? `${labelBrowseIdx + 1} / ${labelBrowseInst.length}`
      : '0 / 0';
  }
  const re = document.getElementById('labelBrowseReclass');
  if (re) {
    const b = frames[currentIndex]?.boxes?.find((x) => x.id === selectedBoxId);
    if (b) {
      re.innerHTML = `
        <span class="text-[10px] text-amber-100/70 shrink-0">本框改类</span>
        <select onchange="changeBoxLabel(${b.id}, this.value)" class="theme-subpanel max-w-[11rem] min-w-0 bg-[#0B0F17] border border-amber-500/40 rounded-md px-1.5 py-0.5 text-[11px] text-slate-100 focus:outline-none focus:border-amber-400" title="将当前选中框改到其它类别">
          ${_boxLabelOptionsHtml(b.label)}
        </select>`;
    } else {
      re.innerHTML = `<span class="text-[10px] text-amber-100/50">选中框后可改类</span>`;
    }
  }
}

function frameMatchesCurrentFilter(f) {
  if (currentFilter === 'all') return true;
  if (currentFilter === 'unlabeled') return !frameHasAnnotations(f);
  if (currentFilter === 'ai_empty') return !!(f && f.aiEmpty) && !frameHasAnnotations(f);
  return (f?.status || 'pending') === currentFilter;
}

function syncFilmFilterButtons() {
  ['all', 'unlabeled', 'pending', 'pass', 'reject'].forEach((k) => {
    const el = document.getElementById(`flt-${k}`);
    if (el) el.className = k === currentFilter ? 'py-1 rounded bg-slate-700 text-white' : 'py-1 rounded text-slate-400';
  });
}

function syncLabelFilterQuickBtns() {
  const allBtn = document.getElementById('labelFilterAllBtn');
  const unBtn = document.getElementById('labelFilterUnlabeledBtn');
  const total = frames.length;
  const nUn = frames.filter((f) => !frameHasAnnotations(f)).length;
  const isAll = !labelBrowseName && currentFilter === 'all';
  const isUn = !labelBrowseName && currentFilter === 'unlabeled';
  if (allBtn) {
    allBtn.textContent = `全部素材 (${total})`;
    allBtn.className = isAll
      ? 'flex-1 px-2 py-1 rounded-md border border-blue-500/50 bg-blue-500/15 text-blue-200 font-medium text-left truncate'
      : 'flex-1 px-2 py-1 rounded-md border border-slate-700 bg-[#0B0F17] text-slate-400 hover:text-white hover:border-slate-500 text-left truncate';
  }
  if (unBtn) {
    unBtn.textContent = `未标注 (${nUn})`;
    unBtn.className = isUn
      ? 'shrink-0 px-2 py-1 rounded-md border border-amber-500/50 bg-amber-500/15 text-amber-200 font-medium'
      : 'shrink-0 px-2 py-1 rounded-md border border-slate-700 bg-[#0B0F17] text-slate-400 hover:text-white hover:border-slate-500';
  }
  renderVirtualLabelFilters();
}

function renderVirtualLabelFilters() {
  const wrap = document.getElementById('labelVirtualFilters');
  if (!wrap) return;
  const nAiEmpty = frames.filter((f) => !!(f && f.aiEmpty) && !frameHasAnnotations(f)).length;
  const active = !labelBrowseName && currentFilter === 'ai_empty';
  if (!nAiEmpty && !active) {
    wrap.innerHTML = '';
    return;
  }
  const cls = active
    ? 'border-amber-500/70 bg-amber-500/15 text-amber-100'
    : 'border-dashed border-slate-700 bg-[#0B0F17]/60 text-slate-400 hover:border-amber-500/50 hover:text-amber-200';
  wrap.innerHTML = `
    <div onclick="showAiEmptyFrames()" class="theme-subpanel flex items-center justify-between gap-2 p-2 rounded-lg border cursor-pointer transition ${cls}" title="仅用于筛选 AI 预标未检出目标的空帧，不写入标签库或导出数据集">
      <div class="flex items-center gap-2 min-w-0">
        <span class="w-4 h-4 rounded border border-dashed border-current/50 flex items-center justify-center text-[10px] shrink-0">?</span>
        <span class="font-medium truncate">AI 未识别</span>
      </div>
      <span class="text-[10px] font-mono shrink-0 px-1.5 py-0.5 rounded bg-slate-800/90 text-amber-300">${nAiEmpty}</span>
    </div>`;
}

function showAiEmptyFrames() {
  if (!labelBrowseName && currentFilter === 'ai_empty') {
    showAllLabelFrames();
    return;
  }
  labelBrowseName = null;
  labelBrowseInst = [];
  labelBrowseIdx = -1;
  currentFilter = 'ai_empty';
  syncFilmFilterButtons();
  const idx = frames.findIndex((f) => !!(f && f.aiEmpty) && !frameHasAnnotations(f));
  if (idx >= 0) selectFrame(idx);
  else {
    renderAll();
    showToast('暂无 AI 未识别的空帧');
  }
}

function showAllLabelFrames() {
  labelBrowseName = null;
  labelBrowseInst = [];
  labelBrowseIdx = -1;
  currentFilter = 'all';
  syncFilmFilterButtons();
  renderAll();
}

function showUnlabeledFrames() {
  labelBrowseName = null;
  labelBrowseInst = [];
  labelBrowseIdx = -1;
  currentFilter = 'unlabeled';
  syncFilmFilterButtons();
  const idx = frames.findIndex((f) => !frameHasAnnotations(f));
  if (idx >= 0) selectFrame(idx);
  else {
    renderAll();
    showToast('暂无未标注（0框）素材');
  }
}

function onLabelRowClick(name) {
  const n = String(name || '').trim();
  if (!n) return;
  activeLabel = n;
  // 再点当前正在筛选的标签 → 取消筛选，显示全部素材（保留当前画框标签）
  if (labelBrowseName === n) {
    exitLabelBrowse();
    return;
  }
  const inst = collectLabelInstances(n);
  if (!inst.length) {
    labelBrowseName = null;
    labelBrowseInst = [];
    labelBrowseIdx = -1;
    renderAll();
    showToast(`已选用「${n}」（暂无已标实例）`);
    return;
  }
  enterLabelBrowse(n, { switchToObjects: false });
}

function enterLabelBrowse(name, { switchToObjects = false } = {}) {
  const n = String(name || '').trim();
  if (!n) return;
  const inst = collectLabelInstances(n);
  if (!inst.length) {
    showToast(`「${n}」暂无标注实例`);
    return;
  }
  if (currentFilter === 'unlabeled') {
    currentFilter = 'all';
    syncFilmFilterButtons();
  }
  labelBrowseName = n;
  activeLabel = n;
  labelBrowseInst = inst;
  const onSel = inst.findIndex((x) => x.fi === currentIndex && x.id === selectedBoxId);
  const onFrame = inst.findIndex((x) => x.fi === currentIndex);
  labelBrowseIdx = onSel >= 0 ? onSel : (onFrame >= 0 ? onFrame : 0);
  if (switchToObjects && typeof switchRightTab === 'function') switchRightTab('objects');
  jumpToLabelBrowseIndex(labelBrowseIdx, { toast: true });
}

function exitLabelBrowse({ silent = false } = {}) {
  if (!labelBrowseName) return;
  labelBrowseName = null;
  labelBrowseInst = [];
  labelBrowseIdx = -1;
  renderAll();
  if (!silent) showToast('已退出按类查看');
}

function jumpToLabelBrowseIndex(i, { toast = false } = {}) {
  refreshLabelBrowseInstances();
  if (!labelBrowseName) return;
  if (!labelBrowseInst.length) {
    exitLabelBrowse({ silent: true });
    showToast('该类已无实例');
    return;
  }
  labelBrowseIdx = Math.max(0, Math.min(i, labelBrowseInst.length - 1));
  const hit = labelBrowseInst[labelBrowseIdx];
  selectFrame(hit.fi, hit.id);
  if (toast) showToast(`查看「${labelBrowseName}」· ${labelBrowseIdx + 1}/${labelBrowseInst.length}`);
}

function prevLabelInstance() {
  if (!labelBrowseName) return;
  refreshLabelBrowseInstances();
  if (!labelBrowseInst.length) { exitLabelBrowse({ silent: true }); showToast('该类已无实例'); return; }
  if (labelBrowseIdx <= 0) { showToast('已是该类第一处'); return; }
  jumpToLabelBrowseIndex(labelBrowseIdx - 1);
}

function nextLabelInstance() {
  if (!labelBrowseName) return;
  refreshLabelBrowseInstances();
  if (!labelBrowseInst.length) { exitLabelBrowse({ silent: true }); showToast('该类已无实例'); return; }
  if (labelBrowseIdx >= labelBrowseInst.length - 1) { showToast('已是该类最后一处'); return; }
  jumpToLabelBrowseIndex(labelBrowseIdx + 1);
}

/** 标签库多选（批量删除 / 合并） */
let selectedLabelNames = new Set();

function pruneSelectedLabels() {
  const names = new Set(labels.map((l) => l && l.name).filter(Boolean));
  selectedLabelNames = new Set([...selectedLabelNames].filter((n) => names.has(n)));
}

function syncLabelBatchBar() {
  pruneSelectedLabels();
  const n = selectedLabelNames.size;
  const countEl = document.getElementById('labelSelCount');
  if (countEl) countEl.textContent = `已选 ${n}`;
  const mergeBtn = document.getElementById('labelBatchMergeBtn');
  const delBtn = document.getElementById('labelBatchDeleteBtn');
  const canMerge = n >= 2;
  const canDel = n >= 1;
  if (mergeBtn) {
    mergeBtn.disabled = !canMerge;
    mergeBtn.className = canMerge
      ? 'px-1.5 py-0.5 rounded border border-amber-500/50 bg-amber-500/10 text-amber-200 hover:bg-amber-500/20 cursor-pointer'
      : 'px-1.5 py-0.5 rounded border border-slate-700 text-slate-500 opacity-40 cursor-not-allowed';
  }
  if (delBtn) {
    delBtn.disabled = !canDel;
    delBtn.className = canDel
      ? 'px-1.5 py-0.5 rounded border border-rose-500/50 bg-rose-500/10 text-rose-300 hover:bg-rose-500/20 cursor-pointer'
      : 'px-1.5 py-0.5 rounded border border-slate-700 text-slate-500 opacity-40 cursor-not-allowed';
  }
}

function toggleLabelSelect(name, checked) {
  if (checked) selectedLabelNames.add(name);
  else selectedLabelNames.delete(name);
  syncLabelBatchBar();
  syncLabelFilterQuickBtns();
}

function selectAllLabels() {
  labels.forEach((l) => { if (l && l.name) selectedLabelNames.add(l.name); });
  renderLabelsList();
}

function selectUnusedLabels() {
  const used = usedLabelNames();
  selectedLabelNames = new Set(labels.filter((l) => l && l.name && !used.has(l.name)).map((l) => l.name));
  if (!selectedLabelNames.size) showToast('没有未使用的标签');
  renderLabelsList();
}

function clearLabelSelection() {
  selectedLabelNames.clear();
  renderLabelsList();
}

function parseLabelNameList(raw) {
  const parts = String(raw || '').split(/[\n\r,，;；\t]+/);
  const out = [];
  const seen = new Set();
  parts.forEach((p) => {
    const name = String(p || '').trim();
    if (!name || seen.has(name)) return;
    seen.add(name);
    out.push(name);
  });
  return out;
}

function renderLabelsList() {
  document.getElementById('lblCountBadge').textContent = labels.length;
  const hint = document.getElementById('activeLabelHint');
  pruneSelectedLabels();
  if (!labels.length) {
    activeLabel = '';
    selectedLabelNames.clear();
    hint.textContent = '未设置';
    hint.style.color = '#64748b';
    document.getElementById('labelsList').innerHTML =
      `<div class="text-center py-6 text-slate-500">暂无标签，请在下方添加或批量添加</div>`;
    syncLabelBatchBar();
    syncLabelFilterQuickBtns();
    return;
  }
  if (!activeLabel || !labels.some(l => l.name === activeLabel)) activeLabel = labels[0].name;
  hint.textContent = activeLabel;
  const activeColor = activeLabelColor();
  _syncActiveColorSwatch(activeColor);
  hint.style.color = activeColor;
  const used = usedLabelNames();
  document.getElementById('labelsList').innerHTML = labels.map((l, idx) => {
    const n = used.has(l.name) ? countBoxesWithLabel(l.name) : 0;
    const nameHtml = _escapeHtml(l.name);
    const nameAttr = String(l.name).replace(/&/g, '&amp;').replace(/"/g, '&quot;');
    const checked = selectedLabelNames.has(l.name) ? 'checked' : '';
    const browsing = labelBrowseName === l.name;
    const rowBorder = browsing
      ? 'border-amber-500 bg-amber-500/10'
      : activeLabel === l.name
        ? 'border-blue-500 bg-blue-500/10'
        : 'border-slate-800 bg-[#0B0F17]';
    const countBtn = n
      ? `<button type="button" onclick="event.stopPropagation(); enterLabelBrowse(labels[${idx}].name, { switchToObjects: false })" class="text-[10px] font-mono shrink-0 px-1.5 py-0.5 rounded ${browsing ? 'bg-amber-500/30 text-amber-100' : 'bg-slate-800 text-blue-300 hover:bg-blue-500/20'}" title="筛选该类全部 ${n} 处实例">${n}</button>`
      : `<span class="text-[10px] text-slate-600 font-mono shrink-0 px-1" title="暂无实例">0</span>`;
    return `
    <div onclick="onLabelRowClick(labels[${idx}].name)" class="theme-subpanel flex items-center justify-between gap-1.5 p-2 rounded-lg border cursor-pointer ${rowBorder}" title="点击筛选该类素材，再点取消">
      <div class="flex items-center gap-2 min-w-0 flex-1">
        <input type="checkbox" data-label-name="${nameAttr}" ${checked} onclick="event.stopPropagation();" onchange="toggleLabelSelect(this.dataset.labelName, this.checked)" class="shrink-0 rounded border-slate-600 bg-[#0B0F17] text-blue-500 focus:ring-0 focus:ring-offset-0" title="勾选以批量操作">
        <button type="button" onclick="event.stopPropagation(); pickLabelColor(${idx})" class="w-6 h-6 rounded border border-slate-600 shrink-0" style="background:${l.color}" title="标签颜色（同类框共用）"></button>
        <span class="font-medium truncate" title="${nameHtml}">${nameHtml}</span>
        ${countBtn}
      </div>
      <div class="flex items-center gap-0.5 shrink-0" onclick="event.stopPropagation()">
        <button type="button" onclick="renameLabel(${idx})" class="px-1.5 py-0.5 rounded text-slate-400 hover:text-blue-300 hover:bg-slate-700/50" title="重命名">✎</button>
        <button type="button" onclick="labels[${idx}].visible=!labels[${idx}].visible; renderAll();" class="px-1.5 py-0.5 rounded text-slate-400 hover:text-white hover:bg-slate-700/50" title="显隐">${l.visible ? '👁' : '🚫'}</button>
        <button type="button" onclick="deleteLabel(${idx})" class="px-1.5 py-0.5 rounded text-slate-400 hover:text-rose-400 hover:bg-rose-500/10" title="删除">✕</button>
      </div>
    </div>`;
  }).join('');
  syncLabelBatchBar();
  syncLabelFilterQuickBtns();
}

function ensureCanAnnotate() {
  if (!frames.length) { showToast('请先导入图片或文件夹'); return false; }
  if (!activeLabel) { showToast('请先在标签库添加标签'); return false; }
  return true;
}

function addNewLabel() {
  const inp = document.getElementById('newLabelInput'), name = inp.value.trim();
  if (!name) { showToast('请输入标签名'); return; }
  if (labels.some(l => l.name === name)) { showToast('标签已存在'); return; }
  const colorEl = document.getElementById('newLabelColor');
  const preferred = colorEl?.dataset?.color || colorEl?.value || palette[labels.length % palette.length];
  const color = allocUniqueLabelColor(preferred, name);
  if (_normLabelColor(preferred) !== color) showToast('该色已被占用，已自动换成空闲色');
  labels.push({ name, color, visible: true });
  activeLabel = name; inp.value = '';
  if (colorEl) {
    colorEl.dataset.color = color;
    colorEl.value = color;
    colorEl.style.background = color;
  }
  const swatch = document.getElementById('newLabelColorSwatch');
  if (swatch) swatch.style.background = color;
  renderLabelsList();
  showToast(`已添加标签：${name}`);
}

async function renameLabel(idx) {
  const lbl = labels[idx];
  if (!lbl) return;
  const oldName = lbl.name;
  const next = await studioPrompt(`重命名标签「${oldName}」：`, oldName, { title: '重命名标签' });
  if (next == null) return;
  const name = String(next).trim();
  if (!name || name === oldName) return;
  if (labels.some((l, i) => i !== idx && l.name === name)) {
    showToast('标签名已存在');
    return;
  }
  const used = countBoxesWithLabel(oldName);
  lbl.name = name;
  if (used) renameBoxesLabel(oldName, name);
  if (activeLabel === oldName) activeLabel = name;
  if (labelBrowseName === oldName) labelBrowseName = name;
  if (selectedLabelNames.has(oldName)) {
    selectedLabelNames.delete(oldName);
    selectedLabelNames.add(name);
  }
  renderAll();
  showToast(used ? `已重命名，并更新 ${used} 个框` : `已重命名：${name}`);
}

async function deleteLabel(idx) {
  const lbl = labels[idx];
  if (!lbl) return;
  const name = lbl.name;
  const used = countBoxesWithLabel(name);
  let dropBoxes = false;
  if (used > 0) {
    const ok = await studioConfirm(
      `标签「${name}」仍被 ${used} 个框使用。\n\n确定将删除标签并移除这些框。`,
      { title: '删除标签', okText: '删除并清框', danger: true }
    );
    if (!ok) return;
    dropBoxes = true;
  } else {
    const ok = await studioConfirm(`删除未使用标签「${name}」？`, { title: '删除标签', okText: '删除', danger: true });
    if (!ok) return;
  }
  let removed = 0;
  if (dropBoxes) removed = removeBoxesWithLabel(name);
  labels.splice(idx, 1);
  selectedLabelNames.delete(name);
  if (labelBrowseName === name) {
    labelBrowseName = null;
    labelBrowseInst = [];
    labelBrowseIdx = -1;
  }
  if (activeLabel === name) activeLabel = labels[0]?.name || '';
  renderAll();
  showToast(removed ? `已删除标签，并移除 ${removed} 个框` : `已删除标签：${name}`);
}

async function clearUnusedLabels() {
  if (!labels.length) { showToast('标签库为空'); return; }
  const used = usedLabelNames();
  const before = labels.length;
  const kept = labels.filter((l) => used.has(l.name));
  const dropped = before - kept.length;
  if (!dropped) { showToast('没有未使用的标签'); return; }
  const ok = await studioConfirm(
    `将清除 ${dropped} 个未使用标签（有框的保留）。继续？`,
    { title: '清除未使用标签', okText: '清除' }
  );
  if (!ok) return;
  labels = kept;
  pruneSelectedLabels();
  if (!labels.some((l) => l.name === activeLabel)) activeLabel = labels[0]?.name || '';
  renderAll();
  showToast(`已清除 ${dropped} 个未使用标签`);
}

async function addLabelsBulk() {
  const raw = await studioPrompt(
    '每行一个标签名，也可用逗号/分号分隔：',
    '',
    { title: '批量添加标签', okText: '添加', multiline: true }
  );
  if (raw == null) return;
  const names = parseLabelNameList(raw);
  if (!names.length) { showToast('未识别到标签名'); return; }
  let added = 0;
  let skipped = 0;
  names.forEach((name) => {
    if (labels.some((l) => l.name === name)) { skipped += 1; return; }
    const color = allocUniqueLabelColor(palette[labels.length % palette.length], name);
    labels.push({ name, color, visible: true });
    added += 1;
  });
  if (added && !activeLabel) activeLabel = labels[0]?.name || '';
  if (added) activeLabel = names.find((n) => labels.some((l) => l.name === n)) || activeLabel;
  renderAll();
  if (!added) showToast(skipped ? '这些标签均已存在' : '未添加任何标签');
  else showToast(skipped ? `已添加 ${added} 个，跳过 ${skipped} 个已存在` : `已添加 ${added} 个标签`);
}

async function deleteSelectedLabels() {
  pruneSelectedLabels();
  const names = [...selectedLabelNames];
  if (!names.length) { showToast('请先勾选标签'); return; }
  let boxCount = 0;
  names.forEach((n) => { boxCount += countBoxesWithLabel(n); });
  const preview = names.length > 15
    ? `${names.slice(0, 15).join('、')} …等 ${names.length} 个`
    : names.join('、');
  const ok = await studioConfirm(
    boxCount
      ? `将删除 ${names.length} 个标签，并移除其下共 ${boxCount} 个标注框。\n\n${preview}`
      : `将删除 ${names.length} 个未使用标签：\n${preview}`,
    { title: '批量删除标签', okText: boxCount ? '删除并清框' : '删除', danger: true }
  );
  if (!ok) return;
  let removed = 0;
  names.forEach((n) => { removed += removeBoxesWithLabel(n); });
  const drop = new Set(names);
  labels = labels.filter((l) => !drop.has(l.name));
  selectedLabelNames.clear();
  if (labelBrowseName && drop.has(labelBrowseName)) {
    labelBrowseName = null;
    labelBrowseInst = [];
    labelBrowseIdx = -1;
  }
  if (!labels.some((l) => l.name === activeLabel)) activeLabel = labels[0]?.name || '';
  renderAll();
  showToast(removed ? `已删除 ${names.length} 个标签，并移除 ${removed} 个框` : `已删除 ${names.length} 个标签`);
}

let _mergeLabelSourceNames = [];

function syncMergeLabelTargetUI() {
  const sel = document.getElementById('mergeLabelSelect');
  const wrap = document.getElementById('mergeLabelCustomWrap');
  const inp = document.getElementById('mergeLabelCustomInput');
  if (!sel || !wrap) return;
  const isCustom = sel.value === '__custom__';
  wrap.classList.toggle('hidden', !isCustom);
  if (isCustom && inp) setTimeout(() => inp.focus(), 20);
}

function mergeSelectedLabels() {
  pruneSelectedLabels();
  const names = labels.map((l) => l.name).filter((n) => selectedLabelNames.has(n));
  if (names.length < 2) { showToast('请至少勾选 2 个标签再合并'); return; }
  const modal = document.getElementById('mergeLabelModal');
  const srcEl = document.getElementById('mergeLabelSources');
  const cntEl = document.getElementById('mergeLabelSourceCount');
  const sel = document.getElementById('mergeLabelSelect');
  const inp = document.getElementById('mergeLabelCustomInput');
  if (!modal || !sel) return;
  _mergeLabelSourceNames = names.slice();
  if (cntEl) cntEl.textContent = String(names.length);
  if (srcEl) {
    srcEl.innerHTML = names.map((n) => {
      const c = getLabelColor(n);
      const cnt = countBoxesWithLabel(n);
      return `<span class="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-md bg-slate-800/90 border border-slate-700 text-[11px] text-slate-200"><span class="w-2.5 h-2.5 rounded-sm shrink-0" style="background:${c}"></span><span class="truncate max-w-[10rem]">${_escapeHtml(n)}</span><span class="text-slate-500 font-mono text-[10px]">${cnt}</span></span>`;
    }).join('');
  }
  const selectedSet = new Set(names);
  const others = labels.map((l) => l.name).filter((n) => n && !selectedSet.has(n));
  const optHtml = (n) => {
    const esc = String(n).replace(/"/g, '&quot;');
    return `<option value="${esc}">${_escapeHtml(n)} (${countBoxesWithLabel(n)})</option>`;
  };
  let html = `<optgroup label="已勾选标签">${names.map(optHtml).join('')}</optgroup>`;
  if (others.length) {
    html += `<optgroup label="其他已有标签">${others.map(optHtml).join('')}</optgroup>`;
  }
  html += `<option value="__custom__">＋ 自定义新标签…</option>`;
  sel.innerHTML = html;
  sel.value = names[0];
  if (inp) inp.value = '';
  syncMergeLabelTargetUI();
  modal.classList.remove('hidden');
}

function confirmMergeSelectedLabels() {
  const names = _mergeLabelSourceNames.filter((n) => labels.some((l) => l.name === n));
  if (names.length < 2) {
    closeModal('mergeLabelModal');
    showToast('请至少勾选 2 个标签再合并');
    return;
  }
  const sel = document.getElementById('mergeLabelSelect');
  const inp = document.getElementById('mergeLabelCustomInput');
  const isCustom = sel?.value === '__custom__';
  const target = String(isCustom ? (inp?.value || '') : (sel?.value || '')).trim();
  if (!target) {
    showToast('请选择目标标签或输入新标签名');
    if (isCustom && inp) inp.focus();
    return;
  }
  let targetLbl = labels.find((l) => l.name === target);
  if (!targetLbl) {
    targetLbl = labels.find((l) => l.name === names[0]);
    if (!targetLbl) return;
    targetLbl.name = target;
  }
  let renamed = 0;
  names.forEach((n) => {
    if (n === target) return;
    renamed += countBoxesWithLabel(n);
    renameBoxesLabel(n, target);
  });
  const drop = new Set(names.filter((n) => n !== target));
  labels = labels.filter((l) => l.name === target || !drop.has(l.name));
  const seen = new Set();
  labels = labels.filter((l) => {
    if (!l || seen.has(l.name)) return false;
    seen.add(l.name);
    return true;
  });
  if (labelBrowseName && drop.has(labelBrowseName)) {
    labelBrowseName = target;
  }
  syncBoxesColorForLabel(target, targetLbl.color);
  selectedLabelNames.clear();
  _mergeLabelSourceNames = [];
  activeLabel = target;
  closeModal('mergeLabelModal');
  renderAll();
  showToast(renamed ? `已合并为「${target}」，更新 ${renamed} 个框` : `已合并为「${target}」`);
}

function saveFrameNote(v) { if (frames[currentIndex]) frames[currentIndex].note = v; }
function saveFrameVlm(v) { if (frames[currentIndex]) frames[currentIndex].vlmText = v; }
function generateVLMText() {
  const f = frames[currentIndex];
  if (!f) return;
  const names = [...new Set(f.boxes.map(b => b.label))].join('、') || '无明显目标';
  f.vlmText = `低照度端侧监控场景（${f.shortName}），画面包含：${names}（共 ${f.boxes.length} 个实例）。`;
  document.getElementById('frameVlmInput').value = f.vlmText;
}

function renderThumbs() {
  const filtered = frames.filter((f) => {
    if (!frameMatchesCurrentFilter(f)) return false;
    if (labelBrowseName && !frameHasLabel(f, labelBrowseName)) return false;
    return true;
  });
  document.getElementById('thumbList').innerHTML = filtered.map(f => {
    const idx = frames.indexOf(f), isActive = idx === currentIndex;
    const nClass = labelBrowseName
      ? (f.boxes || []).filter((b) => b && b.label === labelBrowseName).length
      : 0;
    const badge = f.status === 'pass'
      ? '<span title="质检合格" class="w-4 h-4 rounded-full bg-emerald-500 text-white flex items-center justify-center text-[9px]">✓</span>'
      : f.status === 'reject'
        ? '<span title="质检不合格" class="w-4 h-4 rounded-full bg-rose-500 text-white flex items-center justify-center text-[9px]">✕</span>'
        : '<span title="未验收" class="w-2.5 h-2.5 rounded-full bg-slate-500/80"></span>';
    const countText = labelBrowseName
      ? `#${String(f.id).padStart(2, '0')} · ${nClass}/${f.boxes.length}`
      : `#${String(f.id).padStart(2, '0')} · ${f.boxes.length}框`;
    return `
      <div id="thumb-${idx}" onclick="selectFrame(${idx})" title="${f.fullName}" class="relative rounded-lg overflow-hidden cursor-pointer border-2 ${isActive ? 'border-blue-500 ring-2 ring-blue-500/30' : 'border-slate-800'}">
        <div class="relative aspect-[4/3] bg-[#1e2022]">${thumbMediaHtml(f, { stroke: 1.4 })}
          <div class="absolute top-1 left-1 px-1 rounded bg-black/65 text-[9px] font-mono text-slate-200 z-[1]">${countText}</div>
          <div class="absolute top-1 right-1 z-[1]">${badge}</div>
          <div class="absolute inset-x-0 bottom-0 px-1.5 py-0.5 bg-gradient-to-t from-black/90 to-transparent z-[1]"><span class="font-mono text-[10px] text-slate-200">${f.shortName}</span></div>
        </div>
      </div>`;
  }).join('');

  const nPass = frames.filter(f => f.status === 'pass').length;
  const nReject = frames.filter(f => f.status === 'reject').length;
  const nPending = frames.filter(f => f.status !== 'pass' && f.status !== 'reject').length;
  const verified = nPass + nReject;
  document.getElementById('progressText').textContent = `${verified}/${frames.length}`;
  document.getElementById('progressBar').style.width = `${frames.length ? (verified/frames.length)*100 : 0}%`;
  const qcStat = document.getElementById('qcStatusStat');
  if (qcStat) qcStat.textContent = `合格 ${nPass} · 不合格 ${nReject} · 未验收 ${nPending}`;
  document.getElementById('pageIndicator').textContent = frames.length ? `${currentIndex + 1} / ${frames.length}` : '0 / 0';
  document.getElementById('currentFilePath').textContent = frames[currentIndex]?.fullName || '未导入样本';
  syncStatusButtons();
}

function selectFrame(idx, preferBoxId = null) {
  cancelPolyDraft();
  // 换帧时复位平移，避免还停在上一张的偏移位置
  canvasPanX = 0;
  canvasPanY = 0;
  if (typeof applyCanvasTransform === 'function') applyCanvasTransform();
  const realImg = document.getElementById('realCanvasImg');
  const empty = document.getElementById('canvasEmptyState');
  const canvas = document.getElementById('imageCanvas');
  if (!frames.length) {
    currentIndex = 0;
    selectedBoxId = null;
    selectedVertexIndex = -1;
    historyStack = [];
    realImg.classList.add('hidden');
    realImg.removeAttribute('src');
    empty.classList.remove('hidden');
    canvas.classList.remove('border', 'border-slate-800', 'shadow-2xl', 'rounded-xl');
    canvas.style.borderRadius = '0';
    fitAnnotateCanvas();
    document.getElementById('frameNoteInput').value = '';
    document.getElementById('frameVlmInput').value = '';
    renderAll();
    return;
  }
  currentIndex = Math.max(0, Math.min(idx, frames.length - 1));
  const f = frames[currentIndex];
  if (preferBoxId != null && f.boxes.some((b) => b.id === preferBoxId)) {
    selectedBoxId = preferBoxId;
  } else if (labelBrowseName) {
    const hit = f.boxes.find((b) => b.label === labelBrowseName);
    selectedBoxId = hit?.id || f.boxes[0]?.id || null;
  } else {
    selectedBoxId = f.boxes[0]?.id || null;
  }
  selectedVertexIndex = -1;
  historyStack = [];
  // 直角、无阴影：原始像素按比例铺满，不套「卡片倒角」
  canvas.classList.remove('rounded-xl', 'shadow-2xl');
  canvas.style.borderRadius = '0';
  canvas.classList.add('bg-[#090D14]');
  if (f.imgUrl) {
    empty.classList.add('hidden');
    const applyFit = () => {
      realImg.classList.remove('hidden');
      fitAnnotateCanvas();
    };
    if (realImg.src === f.imgUrl && realImg.complete && realImg.naturalWidth) {
      applyFit();
    } else {
      realImg.onload = applyFit;
      realImg.onerror = () => {
        realImg.classList.add('hidden');
        empty.classList.remove('hidden');
        fitAnnotateCanvas();
      };
      realImg.src = f.imgUrl;
      if (realImg.complete && realImg.naturalWidth) applyFit();
    }
  } else {
    realImg.classList.add('hidden');
    realImg.removeAttribute('src');
    empty.classList.remove('hidden');
    fitAnnotateCanvas();
  }
  document.getElementById('frameNoteInput').value = f.note || '';
  document.getElementById('frameVlmInput').value = f.vlmText || '';
  renderAll();
  document.getElementById(`thumb-${currentIndex}`)?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
}

function renderAll() {
  if (typeof markStudioDataDirty === 'function') markStudioDataDirty();
  if (labelBrowseName) refreshLabelBrowseInstances();
  renderBoxes(); renderObjectsList(); renderLabelsList(); renderThumbs();
  syncLabelBrowseBar();
  if (typeof _getAnnotateRenderSig === 'function') _lastAnnotateRenderSig = _getAnnotateRenderSig();
  const ds = document.getElementById('page-dataset');
  if (ds && !ds.classList.contains('hidden')) renderDatasetGrid();
  if (typeof scheduleSessionSave === 'function') scheduleSessionSave();
}
function prevImage() {
  if (labelBrowseName || currentFilter !== 'all') {
    for (let i = currentIndex - 1; i >= 0; i--) {
      if ((!labelBrowseName || frameHasLabel(frames[i], labelBrowseName))
        && frameMatchesCurrentFilter(frames[i])) {
        selectFrame(i);
        return;
      }
    }
    showToast(labelBrowseName ? '已是第一张该类样本' : '已是第一张符合筛选的样本');
    return;
  }
  if (currentIndex > 0) selectFrame(currentIndex - 1);
}
function nextImage() {
  if (labelBrowseName || currentFilter !== 'all') {
    for (let i = currentIndex + 1; i < frames.length; i++) {
      if ((!labelBrowseName || frameHasLabel(frames[i], labelBrowseName))
        && frameMatchesCurrentFilter(frames[i])) {
        selectFrame(i);
        return;
      }
    }
    showToast(labelBrowseName ? '已是最后一张该类样本' : '已是最后一张符合筛选的样本');
    return;
  }
  if (currentIndex < frames.length - 1) selectFrame(currentIndex + 1);
}
function frameHasAnnotations(f) {
  return !!(f && Array.isArray(f.boxes) && f.boxes.length > 0);
}

async function recycleHardExamples() {
  const rejects = frames.filter((f) => f && f.status === 'reject');
  if (!rejects.length) {
    showToast('没有不合格样本可回流');
    return;
  }
  const keepOnly = await studioConfirm(
    `共 ${rejects.length} 张不合格。是否仅保留这些难例到工作台？\n（取消=仅筛选查看，不改队列）`,
    { title: '难例回流', okText: '仅保留难例', cancelText: '仅筛选查看' },
  );
  if (keepOnly) {
    frames = rejects.slice();
    currentIndex = 0;
    selectedBoxId = frames[0]?.boxes?.[0]?.id || null;
  }
  if (typeof setFilter === 'function') setFilter('reject');
  // 挂到新任务批次，便于后续导出/复训
  _pendingTaskPayload = {
    name: `难例回流_${new Date().toISOString().slice(0, 16).replace(/[:T]/g, '')}`,
    note: `从工作台回流 ${rejects.length} 张不合格样本`,
    source: 'hard_example',
  };
  if (typeof studioBridge === 'function') studioBridge('studio://tasks-create');
  if (typeof saveCurrentTaskQc === 'function') {
    setTimeout(() => saveCurrentTaskQc(), 400);
  }
  renderAll();
  if (typeof renderDatasetGrid === 'function') renderDatasetGrid();
  showToast(keepOnly
    ? `已回流 ${rejects.length} 张难例到工作台，并创建任务`
    : `已筛选 ${rejects.length} 张不合格，并创建难例任务`);
}

function setStatus(s) {
  if (!frames.length) {
    showToast('请先导入样本');
    return;
  }
  const next = (s === 'pass' || s === 'reject') ? s : 'pending';
  if ((next === 'pass' || next === 'reject') && !frameHasAnnotations(frames[currentIndex])) {
    showToast('当前图无标注，无法验收合格/不合格');
    syncStatusButtons();
    return;
  }
  const prev = frames[currentIndex].status || 'pending';
  frames[currentIndex].status = next;
  // 若当前筛选会把本帧滤掉，切回「全部」以免点完消失像没反应
  if (currentFilter !== 'all' && currentFilter !== next) {
    currentFilter = 'all';
    syncFilmFilterButtons();
  }
  renderThumbs();
  const tip = next === 'pass' ? '已标记：合格' : next === 'reject' ? '已标记：不合格' : '已标记：未验收';
  showToast(prev === next && next === 'pending' ? '当前已是未验收' : tip);
  // 合格/不合格后跳下一张；撤回未验收留在当前帧
  if ((next === 'pass' || next === 'reject') && currentIndex < frames.length - 1) nextImage();
}
function syncStatusButtons() {
  const s = frames[currentIndex]?.status || 'pending';
  const canQc = frameHasAnnotations(frames[currentIndex]);
  const pending = document.getElementById('status-pending');
  const pass = document.getElementById('status-pass');
  const reject = document.getElementById('status-reject');
  if (pending) {
    pending.disabled = false;
    pending.className = `px-2 py-1 rounded-md cursor-pointer ${s === 'pending' ? 'bg-slate-600 text-white font-medium' : 'text-slate-400 hover:text-white hover:bg-slate-700/50'}`;
  }
  if (pass) {
    pass.disabled = !canQc;
    pass.title = canQc
      ? '标记质检合格，并跳下一张（快捷键 1）'
      : '当前图无标注，无法标记合格';
    pass.className = canQc
      ? `px-2 py-1 rounded-md cursor-pointer ${s === 'pass' ? 'bg-emerald-600 text-white font-medium' : 'text-slate-400 hover:text-emerald-400 hover:bg-emerald-500/10'}`
      : 'px-2 py-1 rounded-md cursor-not-allowed opacity-40 text-slate-500';
  }
  if (reject) {
    reject.disabled = !canQc;
    reject.title = canQc
      ? '标记质检不合格，并跳下一张（快捷键 2）'
      : '当前图无标注，无法标记不合格';
    reject.className = canQc
      ? `px-2 py-1 rounded-md cursor-pointer ${s === 'reject' ? 'bg-rose-600 text-white font-medium' : 'text-slate-400 hover:text-rose-400 hover:bg-rose-500/10'}`
      : 'px-2 py-1 rounded-md cursor-not-allowed opacity-40 text-slate-500';
  }
}

function initQcStatusButtons() {
  const map = [
    ['status-pending', 'pending'],
    ['status-pass', 'pass'],
    ['status-reject', 'reject'],
  ];
  map.forEach(([id, status]) => {
    const el = document.getElementById(id);
    if (!el || el.dataset.qcBound === '1') return;
    el.dataset.qcBound = '1';
    el.addEventListener('click', (e) => {
      e.preventDefault();
      e.stopPropagation();
      setStatus(status);
    });
  });
  syncStatusButtons();
}
function setFilter(flt) {
  currentFilter = flt;
  if (flt === 'unlabeled') {
    labelBrowseName = null;
    labelBrowseInst = [];
    labelBrowseIdx = -1;
  }
  syncFilmFilterButtons();
  renderThumbs();
  syncLabelBrowseBar();
  syncLabelFilterQuickBtns();
}
function toggleDockSide() {
  const p = document.getElementById('filmstripPanel');
  const btn = document.getElementById('dockToggleBtn');
  if (!p) return;
  if (dockSide === 'left') {
    dockSide = 'right';
    p.classList.replace('order-2', 'order-4');
    p.classList.add('dock-right');
    if (btn) btn.title = '帧列在右侧，点击移到左侧';
  } else {
    dockSide = 'left';
    p.classList.replace('order-4', 'order-2');
    p.classList.remove('dock-right');
    if (btn) btn.title = '帧列在左侧，点击移到右侧';
  }
}
function toggleFilmstrip() {
  const panel = document.getElementById('filmstripPanel');
  if (!panel) return;
  const hidden = panel.classList.toggle('hidden');
  const collapseBtn = document.getElementById('collapseThumbBtn');
  if (collapseBtn) collapseBtn.textContent = '收起';
  const expandBtn = document.getElementById('expandFilmstripBtn');
  if (expandBtn) expandBtn.classList.toggle('hidden', !hidden);
  const g = document.getElementById('annotateGutterFilm');
  if (g) g.classList.toggle('hidden', hidden);
  if (typeof fitAnnotateCanvas === 'function') {
    requestAnimationFrame(() => fitAnnotateCanvas());
  }
}
function toggleEnhancePanel() {
  const panel = document.getElementById('enhancePanel');
  if (!panel) return;
  panel.classList.toggle('hidden');
}
function applyFilters() {
  let b = Number(document.getElementById('brightSlider').value), c = Number(document.getElementById('contrastSlider').value);
  document.getElementById('brightVal').textContent = b.toFixed(2); document.getElementById('contrastVal').textContent = c.toFixed(2);
  document.getElementById('opacityVal').textContent = `${Math.round(Number(document.getElementById('opacitySlider').value)*100)}%`;
  if (document.getElementById('claheToggle').checked) { b *= 1.2; c *= 1.45; }
  const f = `brightness(${b}) contrast(${c}) ${document.getElementById('thermalToggle').checked ? 'sepia(1) hue-rotate(180deg) saturate(3)' : ''}`;
  document.getElementById('realCanvasImg').style.filter = f;
  renderBoxes();
}
function resetEnhance() { document.getElementById('brightSlider').value=1; document.getElementById('contrastSlider').value=1; document.getElementById('opacitySlider').value=0.22; document.getElementById('claheToggle').checked=false; document.getElementById('thermalToggle').checked=false; applyFilters(); }
function toggleGrid() { document.getElementById('gridOverlay').classList.toggle('hidden'); }
function updateConf(v) { document.getElementById('confVal').textContent = Number(v).toFixed(2); renderBoxes(); }
function switchRightTab(t) { ['objects','labels','vlm'].forEach(x => { document.getElementById(`panel-${x}`).classList.toggle('hidden', x!==t); document.getElementById(`tab-${x}`).className = x===t ? 'flex-1 py-2.5 text-center font-medium text-blue-400 border-b-2 border-blue-500' : 'flex-1 py-2.5 text-center font-medium text-slate-400'; }); }

function handleLocalFiles(fileList, isFolder) {
  const imgs = Array.from(fileList).filter(f => f.type.startsWith('image/'));
  if (!imgs.length) return showToast('未检测到图片文件');
  const mode = document.getElementById('importMode').value, base = mode==='append' ? frames.length : 0;
  const added = imgs.map((f, i) => ({ id: base+i+1, shortName: f.name.slice(0,10), fullName: f.webkitRelativePath||f.name, status:'pending', imgUrl: URL.createObjectURL(f), vlmText:'', note:'', boxes:[] }));
  frames = mode==='replace' ? added : frames.concat(added);
  if (mode==='replace') currentIndex = 0;
  closeModal('importModal'); selectFrame(currentIndex); renderDatasetGrid(); showToast(`成功导入 ${imgs.length} 张图像`);
}

// ================= 标注页分栏（从 train.js 迁回本域） =================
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

