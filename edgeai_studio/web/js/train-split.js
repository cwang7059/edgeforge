/** EdgeAI Studio — 训练页：布局分栏 */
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
