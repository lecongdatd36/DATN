const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

test('camera and challenge start together; three frames retain two seconds of pacing', async () => {
  const nodes = new Map();
  const element = key => {
    if (!nodes.has(key)) nodes.set(key, {
      textContent: '', dataset: {}, classList: {add() {}, remove() {}},
      addEventListener(event, fn) { this[event] = fn; },
    });
    return nodes.get(key);
  };
  const button = element('button');
  button.dataset.clockAction = 'AUTO';
  const video = element('video');
  Object.assign(video, {videoWidth: 640, videoHeight: 480, readyState: 4, play: async () => {}});
  const root = {
    dataset: {apiUrl: '/camera'}, hasAttribute: () => false,
    querySelector: element, querySelectorAll: () => [button],
  };
  let releaseCamera;
  const camera = new Promise(resolve => { releaseCamera = resolve; });
  const requests = [];
  const waits = [];
  const context = {
    console, AbortController, Intl, Date, JSON, Promise,
    navigator: {mediaDevices: {getUserMedia: () => camera}},
    window: {isSecureContext: true, addEventListener() {}, matchMedia: () => ({matches: false})},
    document: {
      cookie: '', addEventListener() {},
      querySelector: key => key === '[data-clock]' ? null : key.startsWith('[data-face-') ? root : null,
      createElement: () => ({getContext: () => ({drawImage() {}}), toDataURL: () => 'data:image/jpeg;base64,frame'}),
    },
    setTimeout(fn, ms) { if (ms === 1000) { waits.push(ms); queueMicrotask(fn); } return 1; },
    clearTimeout() {},
    fetch: async (url, options) => {
      const body = JSON.parse(options.body);
      requests.push(body);
      const step = requests.filter(row => row.operation === 'frame').length;
      const result = body.operation === 'start'
        ? {id: 'challenge', pose: 'CENTER', step: 0}
        : {ok: true, done: step === 3, recorded: step === 3, step, pose: 'CENTER', message: 'OK'};
      return {ok: true, headers: {get: () => 'application/json'}, json: async () => result};
    },
  };
  vm.runInNewContext(fs.readFileSync('static/js/attendance-camera.js', 'utf8'), context);
  const finished = button.click();
  assert.equal(requests.length, 1, 'challenge starts before camera permission resolves');
  releaseCamera({active: true, getTracks: () => [{stop() {}}]});
  await finished;
  assert.equal(requests.filter(row => row.operation === 'frame').length, 3);
  assert.deepEqual(waits, [1000, 1000]);
  assert.equal(element('progress').value, 3);
  assert.equal(element('[data-record-state]').textContent, 'Đã ghi công thành công');
});
