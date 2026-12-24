// Rules of the hosted call for a monitor without a picture, with a scripted model and
// transport: node tests/call_rules.js
const fs = require('fs'), assert = require('assert');
const real = performance.now.bind(performance);
let shift = 0, channel;
globalThis.performance = {now:() => real() + shift, timeOrigin:0};
globalThis.window = globalThis;
const track = {stop() {}, requestFrame() {}}, stream = {getAudioTracks:() => [track], getVideoTracks:() => [track], getTracks:() => [track]};
const context = {drawImage() {}, fillRect() {}, fillText() {}, getImageData:(x, y, w, h) => ({data:new Uint8ClampedArray(4 * w * h)})};
globalThis.document = {createElement:() => ({getContext:() => context, captureStream:() => stream, toDataURL:() => 'data:image/jpeg;base64,'})};
globalThis.AudioContext = class { resume() {} createMediaStreamDestination() { return {stream}; } };
globalThis.EncodedVideoChunk = class {};
globalThis.VideoDecoder = class { constructor(o) { this.output = o.output; } configure() {} decode() { this.output({close() {}}); } };
globalThis.RTCPeerConnection = class {
  addTrack() {} addTransceiver() { return {sender:{}}; } createOffer() {} setRemoteDescription() {}
  createDataChannel() { return channel = {readyState:'open', sent:[], send(x) { this.sent.push(JSON.parse(x)); }}; }
  setLocalDescription() { this.localDescription = {sdp:''}; }
  getStats() { return new Map(); }
};
const done = [];
window.offer = async () => '';
window.execute = async batch => { done.push(batch.steps[0]); return {state:'dispatched'}; };
window.interruptInput = window.revoke = () => {};
const speech = eval(fs.readFileSync('buddy/speech.js', 'utf8'));

(async () => {
  const start = eval(fs.readFileSync('buddy/call.js', 'utf8'));
  await start({local:true, batches:0, tiles:[[0, 0, 720, 450], [720, 0, 720, 450], [0, 450, 720, 450], [720, 450, 720, 450]], missing:[0]}, speech);
  const tell = m => channel.onmessage({data:JSON.stringify(m)});
  const picture = index => window.push({index, key:true, ts:0, v:''});
  const respond = () => tell({delegation_id:'job', event:{type:'response.created'}});
  let calls = 0;
  async function act(step) {
    const call_id = 'c' + calls++;
    await tell({delegation_id:'job', event:{type:'response.output_item.done', item:{type:'function_call', name:'input', call_id, arguments:JSON.stringify({steps:[step], scope:'application'})}}});
    const {output} = channel.sent.map(m => m.item).find(i => i?.call_id === call_id);
    return JSON.parse(output);
  }
  for (const index of [1, 2, 3]) picture(index);
  stats.bytes = 1;
  await tell({type:'session.input_transcript.delta', delta:'open it'});
  await tell({type:'session.delegation.created', delegation:{id:'job'}});
  respond();
  for (const step of ['click 100 100', 'scroll 100 100 3', 'drag 900 100 100 100', 'drag 800 50 100 500'])
    assert.match((await act(step)).reason, /no picture of that monitor yet/, step);
  // The worker would read these as numbers too.
  for (const step of ['scroll +100 100 3', 'click 1_00 100', 'click  +100 100'])
    assert.match((await act(step)).reason, /unsupported input/i, step);
  assert.equal((await act('scroll 900 100 3')).state, 'dispatched');
  // The model started on a picture that still showed the monitor dark and takes a while.
  respond();
  picture(0);
  assert.deepEqual(stats.missing, []);
  shift += 5000;
  for (const step of ['click 100 100', 'scroll 100 100 3'])
    assert.match((await act(step)).reason, /no picture of that monitor when you chose/, step);
  // Its next answer knows the picture.
  respond();
  for (const step of ['click 100 100', 'scroll 100 100 3']) assert.equal((await act(step)).state, 'dispatched', step);
  assert.deepEqual(done, ['scroll 900 100 3', 'click 100 100', 'scroll 100 100 3']);
  console.log('call ok');
  process.exit(0);
})().catch(e => { console.error(e); process.exit(1); });
