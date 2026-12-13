const assert = require('node:assert/strict');
const {test} = require('node:test');
const {readFileSync} = require('node:fs');
const {join} = require('node:path');
const {runInNewContext} = require('node:vm');

// Load the same two classic scripts a browser would, without a network or DOM.
const window = {};
for (const path of ['app/web/coach-drills.js', 'static_demo/casebook.js']) {
  runInNewContext(readFileSync(join(__dirname, '..', path), 'utf8'), {window});
}
const {suggest} = window.CoachDrills;

function check(input, expected) {
  const drill = suggest(input);
  assert.equal(drill.id, expected);
  assert.deepEqual(Object.keys(drill).sort(), ['criteria', 'example', 'id', 'prompt', 'skill']);
  assert.ok(Array.isArray(drill.criteria));
  assert.ok(drill.criteria.length >= 2 && drill.criteria.length <= 3);
  for (const text of [drill.skill, drill.prompt, drill.example, ...drill.criteria]) {
    assert.equal(typeof text, 'string');
    assert.ok(text.trim());
    assert.doesNotMatch(text, /秋招|PM 能力|已掌握|你缺乏|未达标/);
  }
  assert.notEqual(drill.prompt, input.question);
  return drill;
}

test('Each published training goal gets an exercise in a different setting', () => {
  const goals = {
    'a-growth-r1': 'count-v1',
    'a-growth-r2': 'estimate-v1',
    'a-growth-r3': 'threshold-v1',
    'a-commercial-r1': 'economics-v1',
    'b-growth-r1': 'assigned-v1',
  };
  for (const [id, expected] of Object.entries(goals)) {
    const round = window.AUTUMN_CASEBOOK.rounds.find(row => row.id === id);
    const source = round.questions.find(q => q.question_id === round.practice.question_id);
    const drill = check({question: source.question, role: round.role, action: round.practice.action}, expected);
    assert.doesNotMatch(drill.prompt, /报名|退订|月付|兴趣标签|活动页/);
  }
});

test('The exercise follows the requested skill ahead of the old topic or role', () => {
  const question = '你怎么处理销售和实施的排期冲突？';
  const role = '后端开发';
  check({question, role, action: '说清个人贡献，不要只描述团队结果。'}, 'ownership-v1');
  check({question, role, action: '请给出更具体的例子。'}, 'coordination-v1');
  check({question: '你接手后怎么安排？', role, action: '讲清排障顺序。'}, 'incident-v1');
  check({question: '怎样估计投放对续费率的直接影响？', action: '设计对照组实验'}, 'comparison-v1');
  check({role:'销售', action:'给出一个结论先行的简短汇报。'}, 'brief-v1');
  check({action:'请解释用户去重口径。'}, 'count-v1');
});

test('A concrete recovery goal takes precedence over job-title defaults', () => {
  check({role:'客户成功经理', action:'学员掉线时，先查影响范围。'}, 'recovery-v1');
  check({role:'客户成功经理', action:'接下来五分钟怎么安排？', criteria:['分别安排受影响的人，说明如何恢复培训。']}, 'recovery-v1');
  check({role:'技术支持工程师', action:'说明分工和验收方式。'}, 'coordination-v1');
});

test('Role supplies a setting even without an old question', () => {
  for (const [role, id] of [
    ['软件开发工程师', 'engineering-v1'], ['项目经理', 'coordination-v1'], ['用户运营', 'operations-v1'],
    ['大客户销售', 'sales-v1'], ['客户成功经理', 'sales-v1'], ['ＳＲＥ', 'engineering-v1'],
  ]) check({role}, id);
});

test('No claim or transcript is carried into a generic exercise', () => {
  const question = '给我讲讲未公开的项目 X9Q。';
  const first = check({question, role: '档案员'}, 'decision-v1');
  assert.doesNotMatch(JSON.stringify(first), /X9Q/);
  first.criteria[0] = '我的私人笔记';
  assert.notEqual(suggest({question}).criteria[0], first.criteria[0]);
  assert.notEqual(suggest({question: first.prompt}).prompt, first.prompt);
  const original = suggest({role:'后端开发'});
  assert.notEqual(suggest({question:original.prompt, role:'后端开发'}).prompt, original.prompt);
});

test('General interview themes work across industries', () => {
  for (const [action, id] of [
    ['用经历解释求职动机', 'motivation-v1'], ['说清失败后如何修正', 'reflection-v1'],
    ['在资源有限时说明取舍', 'priority-v1'], ['交代样本偏差和限制', 'sample-v1'],
    ['用证据量化结果', 'impact-v1'], ['设置护栏指标', 'guardrail-v1'],
  ]) check({action}, id);
});

test('manual selection covers every topic without mutating the bank', () => {
  const list = window.CoachDrills.choices();
  assert.equal(list.length, 21);
  assert.equal(new Set(list.map(item => item.id)).size, list.length);
  assert.equal(new Set(list.map(item => item.prompt)).size, list.length);
  list[0].criteria.length = 0;
  assert.ok(window.CoachDrills.choices()[0].criteria.length);
});
