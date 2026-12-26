/** EdgeAI Studio — 训练页：损失/mAP 曲线 */
// 真训练曲线点：{ epoch, map50, box_loss }
let trainCurvePts = [];

function _setTrainChartEmpty(show) {
  const empty = document.getElementById('trainChartEmpty');
  if (empty) empty.classList.toggle('hidden', !show);
}

function resetTrainCurve() {
  trainCurvePts = [];
  const mapEl = document.getElementById('trainMapCurve');
  const lossEl = document.getElementById('trainLossCurve');
  if (mapEl) mapEl.setAttribute('d', '');
  if (lossEl) lossEl.setAttribute('d', '');
  _setTrainChartEmpty(true);
}

function _normMap(v) {
  const n = Number(v);
  if (Number.isNaN(n)) return null;
  return n > 1 ? n / 100 : n; // 兼容 0~1 与百分数
}

function _pointsToPath(pts) {
  if (!pts.length) return '';
  if (pts.length === 1) return `M ${pts[0].x.toFixed(1)} ${pts[0].y.toFixed(1)}`;
  return pts.map((p, i) => `${i ? 'L' : 'M'} ${p.x.toFixed(1)} ${p.y.toFixed(1)}`).join(' ');
}

function _renderTrainCurves() {
  const W = 500, H = 120, padY = 10;
  const totalHint = Math.max(
    1,
    ...trainCurvePts.map(p => p.epoch || 0),
    parseInt((document.getElementById('trainEpochText').textContent || '').split('/').pop(), 10) || 1
  );
  const mapVals = trainCurvePts.map(p => _normMap(p.map50)).filter(v => v != null);
  const lossVals = trainCurvePts.map(p => p.box_loss).filter(v => v != null && !Number.isNaN(Number(v))).map(Number);
  const lossMin = lossVals.length ? Math.min(...lossVals) : 0;
  const lossMax = lossVals.length ? Math.max(...lossVals) : 1;
  const lossSpan = Math.max(1e-6, lossMax - lossMin);

  const mapPts = [];
  const lossPts = [];
  trainCurvePts.forEach(p => {
    const x = ((Math.max(1, p.epoch) - 1) / Math.max(1, totalHint - 1 || 1)) * W;
    const map = _normMap(p.map50);
    if (map != null) {
      // mAP 越高越靠上
      mapPts.push({ x, y: padY + (1 - Math.min(1, Math.max(0, map))) * (H - 2 * padY) });
    }
    if (p.box_loss != null && !Number.isNaN(Number(p.box_loss))) {
      const t = (Number(p.box_loss) - lossMin) / lossSpan;
      // loss 越高越靠上（训练中应逐渐下降）
      lossPts.push({ x, y: padY + (1 - t) * (H - 2 * padY) });
    }
  });
  // 单点时稍拉宽，避免看不见
  if (mapPts.length === 1) mapPts.push({ x: Math.min(W, mapPts[0].x + 8), y: mapPts[0].y });
  if (lossPts.length === 1) lossPts.push({ x: Math.min(W, lossPts[0].x + 8), y: lossPts[0].y });
  document.getElementById('trainMapCurve').setAttribute('d', _pointsToPath(mapPts));
  document.getElementById('trainLossCurve').setAttribute('d', _pointsToPath(lossPts));
  _setTrainChartEmpty(!(mapPts.length || lossPts.length));
}

function _upsertTrainCurve(info) {
  const epoch = Math.max(0, Number(info.epoch) || 0);
  if (epoch <= 0 && info.status === 'starting') {
    resetTrainCurve();
    return;
  }
  if (epoch <= 0) return;
  let pt = trainCurvePts.find(p => p.epoch === epoch);
  if (!pt) {
    pt = { epoch, map50: null, box_loss: null };
    trainCurvePts.push(pt);
    trainCurvePts.sort((a, b) => a.epoch - b.epoch);
  }
  if (info.map50 != null) pt.map50 = Number(info.map50);
  if (info.box_loss != null) pt.box_loss = Number(info.box_loss);
  _renderTrainCurves();
}
