'use strict';

function normalizeReviewFlags(data, duration, sourceKey) {
  if (!data || !Array.isArray(data.flags) || data.flags.length > 10000)
    throw new Error('需要含 flags 数组的标记文件，最多 10000 条');
  if (data.source_key && data.source_key !== sourceKey)
    throw new Error('标记属于另一视频，未导入');
  const flags = data.flags.map(flag => {
    if (!flag || typeof flag.time !== 'number' || !Number.isFinite(flag.time) ||
        flag.time < 0 || flag.time > duration ||
        (flag.note !== undefined && (typeof flag.note !== 'string' || flag.note.length > 1000)))
      throw new Error('标记包含无效时间或备注，未导入');
    return {time: Math.min(duration, Math.round(flag.time * 100) / 100), note: flag.note || ''};
  }).sort((a, b) => a.time - b.time);
  return flags.filter((flag, i) => !i || flag.time !== flags[i - 1].time);
}

function compareReviewFlags(flags, detected, tolerance, window) {
  if (!Number.isFinite(tolerance) || tolerance < 0) throw new Error('无效容差');
  const scoped = flags.filter(f => f.time >= window[0] && f.time <= window[1]);
  const times = detected.filter(t => Number.isFinite(t) && t >= window[0] && t <= window[1]);
  const matched = [], missed = [];
  for (const flag of scoped) {
    const best = times.reduce((best, t) => best === null || Math.abs(t - flag.time) < Math.abs(best - flag.time) ? t : best, null);
    if (best !== null && Math.abs(best - flag.time) <= tolerance)
      matched.push({flag: flag.time, detected: best, gap: Math.round((best - flag.time) * 100) / 100});
    else missed.push(flag.time);
  }
  const extra = scoped.length ? times.filter(t => !scoped.some(f => Math.abs(t - f.time) <= tolerance)) : [];
  const rounded = x => Math.round(x * 1000) / 1000;
  return {tolerance, n_flags: scoped.length, n_detected: times.length,
    matched, missed_flags: missed, extra_detected: extra,
    precision: scoped.length && times.length ? rounded((times.length - extra.length) / times.length) : null,
    recall: scoped.length ? rounded(matched.length / scoped.length) : null};
}

function mountReview({data, player, seek, notify, format, changed}) {
  const get = id => document.getElementById(id);
  const key = 'analysis-video:flags:' + data.reviewKey;
  let flags = normalizeReviewFlags({flags: data.reviewFlags || []}, data.duration, data.reviewKey);
  let undo = [], stored = false;
  const storageNote = get('review-storage');
  try {
    const saved = localStorage.getItem(key);
    if (saved !== null) flags = normalizeReviewFlags(JSON.parse(saved), data.duration, data.reviewKey);
    stored = true;
  } catch (_) { storageNote.textContent = '浏览器存储不可用，请导出 JSON 保存标记。'; }
  function packet() { return {schema: 'video-flags@1', source_key: data.reviewKey, flags}; }
  function persist() {
    try {
      localStorage.setItem(key, JSON.stringify(packet()));
      stored = true;
      storageNote.textContent = '标记保存在此浏览器；换浏览器或移动报告前请导出 JSON。';
    } catch (_) {
      stored = false;
      storageNote.textContent = '浏览器未能保存，请导出 JSON 避免丢失。';
    }
  }
  function update(next) {
    undo.push(flags); if (undo.length > 20) undo.shift();
    flags = next; persist(); render(); changed();
  }
  function add(time, note, toggle = false) {
    if (!Number.isFinite(time) || time < 0 || time > data.duration) {
      notify('标记时间须在视频范围内'); return;
    }
    const near = flags.findIndex(f => Math.abs(f.time - time) <= .25);
    if (near >= 0) {
      if (toggle) update(flags.filter((_, i) => i !== near));
      else notify('此处已有标记');
      return;
    }
    if (flags.length >= 10000) { notify('最多保存 10000 个标记'); return; }
    update([...flags, {time: Math.min(data.duration, Math.round(time * 100) / 100), note: note.slice(0, 1000)}].sort((a, b) => a.time - b.time));
  }
  function toggleCurrent() {
    if (!player.getAttribute('src')) { notify('请先选择视频，或手动填写标记时间'); return; }
    add(player.currentTime, '', true);
  }
  function metrics() {
    const detected = data.records.filter(r => r.status === 'accepted' && !(r.sources || []).includes('requested')).map(r => r.time);
    return compareReviewFlags(flags, detected, Number(get('review-tolerance').value), data.window);
  }
  function button(label, title, action) {
    const b = document.createElement('button'); b.type = 'button'; b.textContent = label;
    b.title = title; b.setAttribute('aria-label', title); b.addEventListener('click', action); return b;
  }
  function render() {
    const m = metrics(), pct = v => v === null ? '—' : (v * 100).toFixed(1) + '%';
    get('review-summary').textContent = '标记 ' + m.n_flags + ' · 漏检 ' + m.missed_flags.length +
      ' · 召回率 ' + pct(m.recall) + ' · 精确率 ' + pct(m.precision);
    get('review-undo').disabled = !undo.length;
    const scope = flags.length - m.n_flags;
    get('review-scope').textContent = scope ? '另有 ' + scope + ' 个标记位于本分析区间外，不参与评估。' : '';
    const list = get('review-list'); list.replaceChildren();
    const onlyMissed = get('review-filter').value === 'missed';
    for (const flag of flags.filter(f => f.time >= data.window[0] && f.time <= data.window[1])) {
      const hit = m.matched.find(row => row.flag === flag.time);
      if (onlyMissed && hit) continue;
      const row = document.createElement('div'); row.className = 'review-row';
      row.append(button(format(flag.time, true), '跳转标记 ' + format(flag.time, true), () => seek(flag.time, false, false)));
      const note = document.createElement('span'); note.className = 'review-note'; note.textContent = flag.note || '未填写备注';
      const verdict = document.createElement('span'); verdict.className = hit ? 'review-hit' : 'review-missed';
      verdict.textContent = hit ? '命中 · ' + (hit.gap >= 0 ? '+' : '') + hit.gap.toFixed(2) + 's' : '漏检';
      row.append(note, verdict, button('×', '删除 ' + format(flag.time, true) + ' 的标记', () => update(flags.filter(f => f !== flag))));
      list.append(row);
    }
    get('review-empty').hidden = list.children.length > 0;
    get('review-empty').textContent = onlyMissed ? '当前区间没有漏检标记。' : '按 F 标记当前时刻，或填写时间添加标记。';
    const extra = get('review-extra'); extra.replaceChildren();
    get('review-extra-count').textContent = '未落在标记附近的检测帧（' + m.extra_detected.length + '）';
    for (const time of m.extra_detected) extra.append(button(format(time, true), '跳转检测帧 ' + format(time, true), () => seek(time, false, false)));
    get('review-extras').hidden = !m.n_flags || !m.extra_detected.length;
  }
  function download(name, value) {
    const url = URL.createObjectURL(new Blob([JSON.stringify(value, null, 2)], {type: 'application/json;charset=utf-8'}));
    const a = document.createElement('a'); a.href = url; a.download = name; a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
  get('review-form').addEventListener('submit', e => {
    e.preventDefault(); if (!e.currentTarget.reportValidity()) return;
    add(Number(get('review-time').value), get('review-note').value);
  });
  get('review-time').max = String(data.duration);
  get('review-current').addEventListener('click', toggleCurrent);
  get('review-undo').addEventListener('click', () => { if (!undo.length) return; flags = undo.pop(); persist(); render(); changed(); });
  get('review-tolerance').addEventListener('change', () => {
    const input = get('review-tolerance');
    if (!input.checkValidity() || !input.value) { input.value = '2'; notify('容差范围为 0.1–10 秒'); }
    render();
  });
  get('review-filter').addEventListener('change', render);
  get('review-export').addEventListener('click', () => download('user_flags.json', packet()));
  get('review-compare').addEventListener('click', () => download('compare.json', {...packet(), run: data.run, window: data.window, ...metrics()}));
  get('review-import').addEventListener('change', async e => {
    const file = e.target.files[0]; if (!file) return;
    try {
      if (file.size > 4 * 1024 * 1024) throw new Error('标记文件不能超过 4 MiB');
      const input = JSON.parse(await file.text());
      const imported = normalizeReviewFlags(input, data.duration, data.reviewKey);
      const merged = normalizeReviewFlags({flags: [...flags, ...imported]}, data.duration, data.reviewKey);
      update(merged); notify(input.source_key ? '标记已合并' : '旧格式标记已合并，请核对是否属于此视频');
    } catch (error) { notify(error.message || '标记文件无法读取，原标记未改变'); }
    e.target.value = '';
  });
  if (stored) storageNote.textContent = '标记保存在此浏览器；换浏览器或移动报告前请导出 JSON。';
  if (data.reviewWarnings?.length) { get('review-warning').hidden = false; get('review-warning').textContent = data.reviewWarnings.join('；'); }
  render();
  return {times: () => flags.map(f => f.time), toggleCurrent};
}

if (typeof module !== 'undefined') module.exports = {normalizeReviewFlags, compareReviewFlags};
