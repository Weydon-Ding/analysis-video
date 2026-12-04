const test = require('node:test');
const assert = require('node:assert/strict');
const {normalizeReviewFlags: normalize, compareReviewFlags: compare} = require('../../src/analysis_video/templates/report-review.js');

test('旧 GUI 标记可导入，排序、去重并保留备注', () => {
  assert.deepEqual(normalize({flags: [{time: 2, note: 'later'}, {time: 1}, {time: 2}]}, 10, 'a'),
    [{time: 1, note: ''}, {time: 2, note: 'later'}]);
});

test('拒绝其他视频和无效标记，不进行部分导入', () => {
  assert.throws(() => normalize({source_key: 'b', flags: []}, 10, 'a'));
  for (const flag of [{time: -1}, {time: 11}, {time: NaN}, {time: true}, {time: '2'}, {time: 1, note: {}}, {time: 1, note: 'x'.repeat(1001)}])
    assert.throws(() => normalize({flags: [{time: 0}, flag]}, 10, 'a'));
  assert.throws(() => normalize({flags: Array(10001).fill({time: 0})}, 10, 'a'));
});

test('视频末尾取整不越界，导出后可再次导入', () => {
  const flags = normalize({flags: [{time: 4.006}]}, 4.006, 'a');
  assert.deepEqual(normalize({source_key: 'a', flags}, 4.006, 'a'), flags);
});

test('无人工标记不能将全部检测判为误检', () => {
  const result = compare([], [1, 2], 2, [0, 10]);
  assert.equal(result.recall, null);
  assert.equal(result.precision, null);
  assert.deepEqual(result.extra_detected, []);
});

test('按最近时间和容差统计命中、漏检、多余帧', () => {
  const result = compare([{time: 1}, {time: 5}, {time: 9}], [1.5, 5.8, 7], 1, [0, 10]);
  assert.deepEqual(result.matched, [{flag: 1, detected: 1.5, gap: .5}, {flag: 5, detected: 5.8, gap: .8}]);
  assert.deepEqual(result.missed_flags, [9]);
  assert.deepEqual(result.extra_detected, [7]);
  assert.equal(result.recall, .667);
  assert.equal(result.precision, .667);
});

test('区间外标记不计为漏检；容差边界计为命中', () => {
  const result = compare([{time: 0}, {time: 5}, {time: 12}], [0, 6, 12], 1, [4, 10]);
  assert.equal(result.n_flags, 1);
  assert.equal(result.n_detected, 1);
  assert.equal(result.recall, 1);
  assert.equal(result.precision, 1);
});

test('无检测结果时保留漏检，精确率留空', () => {
  const result = compare([{time: 3}], [], 2, [0, 10]);
  assert.equal(result.precision, null);
  assert.equal(result.recall, 0);
  assert.deepEqual(result.missed_flags, [3]);
});
