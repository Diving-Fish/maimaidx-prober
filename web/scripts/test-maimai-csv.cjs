const assert = require('node:assert/strict');
const test = require('node:test');
const maimaiCsv = require('../src/scripts/maimaiCsv');

const record = {
  title: '示例, Chart', type: 'DX', level_label: 'Expert', level: '11+',
  ds: 11.8, achievements: 99.8765, dxScore: 1234, ra: 250,
};
const prefix = '"示例, Chart",DX,Expert,11+,11.8,99.8765,1234,250';

test('maimai CSV appends FC and FS codes after the original eight columns', () => {
  const statuses = [['fc', 'sync'], ['fcp', 'fs'], ['ap', 'fsp'], ['app', 'fsd'], ['fc', 'fsdp']];
  const records = statuses.map(([fc, fs]) => ({...record, fc, fs}));
  assert.equal(maimaiCsv(records), [
    '曲名,类别,难度,等级,定数,达成率,DX分数, DX Rating,FC,FS',
    ...statuses.map(([fc, fs]) => `${prefix},${fc},${fs}`),
    '',
  ].join('\n'));
});

test('absent statuses leave their own cells empty', () => {
  const csv = maimaiCsv([record, {...record, fc: '', fs: 'fs'}, {...record, fc: 'ap', fs: null}]);
  assert.deepEqual(csv.split('\n').slice(1), [`${prefix},,`, `${prefix},,fs`, `${prefix},ap,`, '']);
});
