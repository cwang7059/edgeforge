/** EdgeAI Studio — 启动：快捷键与首屏渲染 */
window.addEventListener('keydown', (e) => {
  if (['INPUT','TEXTAREA','SELECT'].includes(document.activeElement.tagName)) return;
  const k = e.key.toLowerCase();
  if (k==='r') setTool('draw'); else if (k==='v') setTool('select');
  else if (k==='p') setTool('polygon'); else if (k==='l') setTool('polyline');
  else if (k==='h') toggleAllBoxes();
  else if (k==='c') copyPrevFrameBoxes();
  else if (k==='m') openAIModal();
  else if (k===' ') {
    e.preventDefault();
    if (e.repeat) return;
    // 按住空格拖动画布；松手且未拖动时仍切换播放
    if (typeof spacePanHeld !== 'undefined') {
      spacePanHeld = true;
      spaceDidPan = false;
      const vp = document.getElementById('canvasViewport');
      if (vp && typeof isPanningCanvas !== 'undefined' && !isPanningCanvas) vp.style.cursor = 'grab';
    } else {
      togglePlaySequence();
    }
  }
  else if (k==='a') prevImage(); else if (k==='d') nextImage();
  else if (k==='j') { e.preventDefault(); prevLabelInstance(); }
  else if (k==='k') { e.preventDefault(); nextLabelInstance(); }
  else if (k==='1') setStatus('pass'); else if (k==='2') setStatus('reject');
  else if (k==='i') setStatus('pending');
  else if (e.key==='Enter' && (currentTool==='polygon'||currentTool==='polyline')) { e.preventDefault(); finishPolyDraft(); }
  else if (e.key==='Escape') {
    if (typeof polyPoints !== 'undefined' && polyPoints.length) cancelPolyDraft();
    else if (typeof labelBrowseName !== 'undefined' && labelBrowseName) exitLabelBrowse();
    else cancelPolyDraft();
  }
  else if (e.key==='Delete'||e.key==='Backspace') deleteSelectedBox();
  else if (e.ctrlKey&&k==='s'){ e.preventDefault(); studioSaveLabels(); }
  else if (e.ctrlKey&&k==='z'){e.preventDefault(); undoAction();} else if (e.key==='?') openShortcutModal();
});
window.addEventListener('keyup', (e) => {
  if (e.key !== ' ') return;
  if (['INPUT','TEXTAREA','SELECT'].includes(document.activeElement.tagName)) return;
  if (typeof spacePanHeld === 'undefined') return;
  const didPan = !!spaceDidPan || (typeof isPanningCanvas !== 'undefined' && isPanningCanvas);
  spacePanHeld = false;
  if (typeof endCanvasPan === 'function') endCanvasPan();
  const vp = document.getElementById('canvasViewport');
  if (vp) vp.style.cursor = '';
  if (!didPan && typeof togglePlaySequence === 'function') togglePlaySequence();
});
document.getElementById('canvasViewport').addEventListener('wheel', (e) => { e.preventDefault(); changeZoom(e.deltaY<0?0.1:-0.1); }, { passive:false });
(function _bindAnnotateCanvasFit() {
  const vp = document.getElementById('canvasViewport');
  if (!vp) return;
  let t = null;
  const schedule = () => {
    if (t) clearTimeout(t);
    t = setTimeout(() => { t = null; fitAnnotateCanvas(); }, 60);
  };
  if (typeof ResizeObserver !== 'undefined') {
    new ResizeObserver(schedule).observe(vp);
  } else {
    window.addEventListener('resize', schedule);
  }
})();
setTool('draw');
selectFrame(0);
renderDatasetGrid();
if (typeof initAnnotateSplit === 'function') initAnnotateSplit();
if (typeof initQcStatusButtons === 'function') initQcStatusButtons();
if (typeof tryRestoreAnnotateSession === 'function') {
  setTimeout(() => tryRestoreAnnotateSession(), 120);
}
if (typeof startBackgroundPreload === 'function') {
  startBackgroundPreload();
}
// 页面隐藏/卸载前再刷一次草稿（关闭窗口时 Qt 侧不再异步拉 JS）
window.addEventListener('pagehide', () => {
  if (typeof scheduleSessionSave === 'function') scheduleSessionSave(true);
});
document.addEventListener('visibilitychange', () => {
  if (document.visibilityState === 'hidden' && typeof scheduleSessionSave === 'function') {
    scheduleSessionSave(true);
  }
});
