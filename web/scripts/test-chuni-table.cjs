const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const Vue = require('vue');
const {compileToFunctions, parseComponent} = require('vue-template-compiler');

const source = fs.readFileSync(path.join(__dirname, '../src/components/ChuniTable.vue'), 'utf8');
const {render} = compileToFunctions(parseComponent(source).template.content);
const table = new Vue({data: {limit: 30, headers: [], items: [], search: '', loading: false}});
const slots = render.call(table).data.scopedSlots;

function cellText(field, item) {
  const slot = slots['item.' + field];
  if (!slot) return String(item[field]);
  const text = node => node.text ?? node.children.map(text).join('');
  return slot({item}).map(text).join('').trim();
}

test('Chunithm chart constants keep one decimal place', () => {
  assert.equal(cellText('ds', {ds: 15}), '15.0');
  assert.equal(cellText('ds', {ds: 14.2}), '14.2');
});

test('Chunithm ratings show two decimals inside and outside the ranking limit', () => {
  assert.equal(cellText('ra', {rank: 30, ra: 14.2 + 2.15}), '16.35');
  assert.equal(cellText('ra', {rank: 31, ra: 14.2 + 2.15}), '16.35');
  assert.equal(cellText('ra', {rank: 31, ra: 0}), '0.00');
});
