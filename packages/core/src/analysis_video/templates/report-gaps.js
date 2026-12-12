'use strict';

// Reuse the report's time window, canvas helpers and pointer/keyboard transport.
function createSubtitleGapView({data, chapters, segments, surface, grid, cursor, nearest, formatTime, onChange}) {
  const byId = id => document.getElementById(id);
  const empty = !data || !data.gaps.length;
  byId('gap-empty').hidden = !empty;
  byId('gap-content').hidden = empty;
  if (empty) return {draw() {}};
  const number = value => Number(value).toFixed(3);
  const stats = data.statistics;
  byId('gap-summary').textContent = stats.count+' 个间隔 · 均值 '+number(stats.mean)+' 秒 · 标准差 '+number(stats.std)+' 秒 · 中位数 '+number(stats.median)+' 秒 · 零间隔 '+stats.zeroCount+' 个 · 重叠 '+stats.overlapCount+' 个';
  const select = byId('gap-method');
  for (const [value, label] of [['none', '仅看原始间隔'], ['all', '显示全部阈值'], ...data.thresholds.map(t => [t.key, t.label])]) {
    const option = document.createElement('option');
    option.value = value; option.textContent = label; select.append(option);
  }
  select.value = 'mean_std';
  const patterns = [[2, 3], [6, 4], [9, 3, 2, 3], [12, 4], [4, 2, 1, 2], [8, 3, 3, 3], [12, 3, 2, 3, 2, 3]];
  const roles = ['--muted', '--warn', '--accent', '--pink', '--warn', '--accent', '--pink'];
  for (const t of data.thresholds) {
    const row = document.createElement('div'), label = document.createElement('span');
    row.className = 'gap-method-row'; label.textContent = t.label;
    const formula = document.createElement('small'); formula.textContent = t.formula; label.append(formula);
    const value = document.createElement('span'); value.className = 'mono';
    value.textContent = number(t.value)+' 秒 · '+t.count+' 处'+(t.degenerate ? '（离散度为零）' : '');
    row.append(label, value); byId('gap-methods').append(row);
  }
  const boundaries = (chapters || []).filter(ch => ch.start > 0);
  byId('gap-chapter-control').hidden = !boundaries.length;
  const showChapters = byId('gap-chapters');
  showChapters.checked = boundaries.length > 0;
  function selected() { return data.thresholds.filter(t => select.value === 'all' || select.value === t.key); }
  function changed() {
    const chosen = selected();
    byId('gap-selection').textContent = chosen.length === 1
      ? chosen[0].label+'：'+number(chosen[0].value)+' 秒，全片 '+chosen[0].count+' 处超出'+(chosen[0].degenerate ? '；离散度为零，阈值已退化' : '')
      : chosen.length ? '显示全部阈值；重合的线可能互相遮挡，可切换单个方法查看。' : '不显示统计阈值。';
    onChange();
  }
  select.addEventListener('change', changed);
  showChapters.addEventListener('change', onChange);
  changed();

  return {draw(target) {
    const canvas = byId('subtitle-gap-curve'), s = surface(canvas);
    if (!s) return;
    const g = grid(s), {c, pad} = s, {cw, ch, start, end, span, style} = g;
    const lo = Math.max(0, nearest(data.times, start) - 1);
    const hi = Math.min(data.times.length - 1, nearest(data.times, end) + 1);
    const chosen = selected();
    let min = 0, max = 0;
    for (let i = lo; i <= hi; i++) { min = Math.min(min, data.gaps[i]); max = Math.max(max, data.gaps[i]); }
    for (const t of chosen) { min = Math.min(min, t.value); max = Math.max(max, t.value); }
    const range = max - min || 1;
    max += range * .14;
    if (min < 0) min -= range * .08;
    const px = t => pad.l + cw * (t - start) / span;
    const py = value => pad.t + ch * (1 - (value - min) / (max - min));
    c.fillStyle = style.getPropertyValue('--muted'); c.textAlign = 'right';
    for (let i = 0; i <= 3; i++) {
      const value = min + (max - min) * i / 3, y = py(value);
      c.strokeStyle = style.getPropertyValue('--line'); c.beginPath();
      c.moveTo(pad.l, y); c.lineTo(pad.l + cw, y); c.stroke();
      c.fillText(Number(value.toPrecision(3)).toString(), pad.l - 5, y + 3);
    }
    c.save(); c.beginPath(); c.rect(pad.l, pad.t, cw, ch); c.clip();
    if (showChapters.checked) for (const chapter of boundaries) {
      if (chapter.start < start || chapter.start > end) continue;
      const x = px(chapter.start);
      c.strokeStyle = style.getPropertyValue('--pink'); c.lineWidth = 1; c.setLineDash([3, 5]);
      c.beginPath(); c.moveTo(x, pad.t); c.lineTo(x, pad.t + ch); c.stroke();
    }
    for (const t of chosen) {
      const i = data.thresholds.indexOf(t), y = py(t.value);
      c.strokeStyle = style.getPropertyValue(roles[i]); c.lineWidth = 1.4; c.setLineDash(patterns[i]);
      c.beginPath(); c.moveTo(pad.l, y); c.lineTo(pad.l + cw, y); c.stroke();
    }
    c.strokeStyle = style.getPropertyValue('--accent'); c.lineWidth = 1.7; c.setLineDash([]); c.beginPath();
    for (let i = lo; i <= hi; i++) {
      const x = px(data.times[i]), y = py(data.gaps[i]);
      i === lo ? c.moveTo(x, y) : c.lineTo(x, y);
    }
    c.stroke();
    for (let i = lo; i <= hi; i++) {
      const hit = chosen.some(t => data.gaps[i] > t.value);
      c.fillStyle = style.getPropertyValue(hit ? '--warn' : '--accent');
      c.beginPath(); c.arc(px(data.times[i]), py(data.gaps[i]), hit ? 3 : 1.7, 0, Math.PI * 2); c.fill();
    }
    c.restore();
    const i = nearest(data.times, target), previous = segments[i], next = segments[i + 1];
    cursor(canvas, s, g, '最近间隔 '+number(data.gaps[i])+' 秒（上一条结束 '+formatTime(previous.end, true)+' → 下一条开始 '+formatTime(next.start, true)+'）');
  }};
}
