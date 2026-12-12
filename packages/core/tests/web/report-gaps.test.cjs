const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const source = fs.readFileSync(path.join(__dirname, '../../src/analysis_video/templates/report-gaps.js'), 'utf8');

function setup(data, chapters = []) {
  const nodes = new Map(), draws = [], cursors = [];
  let changes = 0, window = [0, 10];
  function node() {
    return {hidden: false, checked: false, value: '', textContent: '', children: [], listeners: {},
      append(...children) { this.children.push(...children); },
      addEventListener(event, listener) { this.listeners[event] = listener; }};
  }
  const document = {createElement: node, getElementById(id) {
    if (!nodes.has(id)) nodes.set(id, node());
    return nodes.get(id);
  }};
  const context = new Proxy({}, {get(target, key) {
    if (key in target) return target[key];
    return (...args) => {
      for (const value of args) if (typeof value === 'number') assert.ok(Number.isFinite(value));
      draws.push([key, ...args]);
    };
  }});
  const create = vm.runInNewContext(source + '; createSubtitleGapView;', {document});
  const view = create({data, chapters,
    segments: [{start: 0, end: 1}, {start: 1, end: 2.5}, {start: 2, end: 2}, {start: 4, end: 5}],
    surface: () => ({c: context, pad: {l: 42, t: 10}}),
    grid: () => ({cw: 240, ch: 100, start: window[0], end: window[1], span: window[1] - window[0],
      style: {getPropertyValue: role => role}}),
    cursor: (...args) => cursors.push(args.at(-1)),
    nearest: (times, target) => times.reduce((best, time, i) =>
      Math.abs(time - target) < Math.abs(times[best] - target) ? i : best, 0),
    formatTime: time => time.toFixed(3), onChange: () => changes++});
  return {view, nodes, draws, cursors, changes: () => changes, setWindow: value => { window = value; }};
}

function data() {
  const keys = ['mean', 'mean_std', 'mean_1_5std', 'mean_2std', 'iqr', 'mad_2', 'mad_3'];
  return {times: [1, 2, 4], gaps: [0, -.5, 2],
    statistics: {count: 3, mean: .5, std: 1.08, median: 0, zeroCount: 1, overlapCount: 1},
    thresholds: keys.map((key, i) => ({key, label: key, formula: key, value: i / 2, count: i < 4 ? 1 : 0,
      degenerate: false}))};
}

test('没有字幕间隔时展示空态，不绘制坐标或统计阈值', () => {
  for (const input of [null, {gaps: []}]) {
    const ui = setup(input);
    ui.view.draw(0);
    assert.equal(ui.nodes.get('gap-empty').hidden, false);
    assert.equal(ui.nodes.get('gap-content').hidden, true);
    assert.equal(ui.draws.length, 0);
  }
});

test('可切换单个、全部及无阈值，缩放后统计仍按全片显示', () => {
  const input = data(), before = JSON.stringify(input), ui = setup(input);
  const select = ui.nodes.get('gap-method');
  assert.equal(select.children.length, 9);
  assert.equal(select.value, 'mean_std');
  assert.equal(ui.nodes.get('gap-methods').children.length, 7);
  const summary = ui.nodes.get('gap-summary').textContent;
  for (const value of ['all', 'none', 'iqr']) {
    select.value = value;
    select.listeners.change();
    ui.view.draw(2);
  }
  assert.equal(ui.changes(), 4);
  ui.setWindow([1.8, 2.2]);
  ui.view.draw(2);
  assert.equal(ui.nodes.get('gap-summary').textContent, summary);
  assert.equal(JSON.stringify(input), before);
  assert.match(ui.cursors.at(-1), /-0.500 秒/);
  assert.match(ui.cursors.at(-1), /2.500 → 下一条开始 2.000/);
});

test('单个零间隔及退化阈值仍可绘图，退化说明可见', () => {
  const input = data();
  input.times = [1]; input.gaps = [0];
  input.statistics = {count: 1, mean: 0, std: 0, median: 0, zeroCount: 1, overlapCount: 0};
  input.thresholds.forEach(t => { t.value = 0; t.count = 0; t.degenerate = t.key !== 'mean'; });
  const ui = setup(input);
  ui.view.draw(1);
  assert.match(ui.nodes.get('gap-selection').textContent, /离散度为零/);
  assert.equal(ui.draws.filter(call => call[0] === 'arc').length, 1);
  assert.match(ui.cursors[0], /0.000 秒/);
});

test('章节叠加排除零秒起点，可关闭并重新绘制', () => {
  const ui = setup(data(), [{start: 0}, {start: 2}, {start: 20}]);
  const checkbox = ui.nodes.get('gap-chapters');
  assert.equal(ui.nodes.get('gap-chapter-control').hidden, false);
  assert.equal(checkbox.checked, true);
  const chapterLines = () => ui.draws.filter(call => call[0] === 'setLineDash' &&
    JSON.stringify(call[1]) === '[3,5]').length;
  ui.view.draw(2);
  assert.equal(chapterLines(), 1);
  checkbox.checked = false;
  checkbox.listeners.change();
  ui.view.draw(2);
  assert.equal(chapterLines(), 1);
});
