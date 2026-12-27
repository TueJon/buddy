// The sound from before the session was ready: 16 kHz samples in, faster speech out.
// Speech keeps its pitch and gets a little faster, long pauses get shorter, until nothing is
// left to catch up with.
(speed = 1.25) => {
  const PIECE = 480, STEP = PIECE / 2, REACH = 160, BLOCK = 320; // 30, 15, 10 and 20 ms
  const PAUSE = 15; // blocks of a pause that are kept, 0.3 s
  const fade = Float32Array.from({length:PIECE}, (_, i) => 0.5 - 0.5 * Math.cos(2 * Math.PI * (i + 0.5) / PIECE));
  let input = new Float32Array(0), quiet = [], judged = 0, floor = 0.003, at = 0, tail = new Float32Array(STEP), follow = null, still = 0;

  function push(samples) {
    const all = new Float32Array(input.length + samples.length);
    all.set(input);
    all.set(samples, input.length);
    input = all;
    for (; judged + BLOCK <= input.length; judged += BLOCK) {
      let sum = 0;
      for (let i = judged; i < judged + BLOCK; i++) sum += input[i] * input[i];
      const level = Math.sqrt(sum / BLOCK);
      // The floor falls quickly and rises slowly. Quiet speech must never count as a pause.
      floor = level < floor ? floor * 0.7 + level * 0.3 : Math.min(0.005, floor * 1.005);
      quiet.push(level < Math.max(0.0012, 1.8 * floor));
    }
  }
  // Whether nothing is said around this place, a little before and after it included.
  function pause(from) {
    const block = Math.floor(from / BLOCK);
    for (let i = Math.max(0, block - 5); i <= block + 8; i++) if (!quiet[i]) return false;
    return true;
  }
  // The place near `wanted` that continues the sound best.
  function fit(wanted) {
    if (!follow) return wanted;
    let best = wanted, most = -Infinity;
    for (let from = Math.max(0, wanted - REACH); from <= wanted + REACH; from += 2) {
      let sum = 0, power = 1e-9;
      for (let i = 0; i < STEP; i += 2) { sum += input[from + i] * follow[i]; power += input[from + i] ** 2; }
      const like = sum / Math.sqrt(power);
      if (like > most) { most = like; best = from; }
    }
    return best;
  }
  return {
    push,
    // Seconds of sound that still wait.
    get left() { return Math.max(0, input.length - at) / 16000; },
    // Whether the newest sound is a pause.
    get rests() { return quiet.length > 6 && quiet.slice(-6).every(Boolean); },
    // The next 15 ms, or null when there is not enough sound yet.
    next() {
      while (pause(at) && ++still > PAUSE * BLOCK / STEP && at + 2 * STEP + PIECE + REACH <= input.length) at += STEP;
      if (!pause(at)) still = 0;
      if (at + PIECE + REACH + STEP > input.length) return null;
      const from = fit(at), out = new Float32Array(STEP);
      for (let i = 0; i < STEP; i++) out[i] = tail[i] + input[from + i] * fade[i];
      tail = Float32Array.from({length:STEP}, (_, i) => input[from + STEP + i] * fade[STEP + i]);
      follow = input.slice(from + STEP, from + PIECE);
      // Close to the present there is nothing to gain any more.
      at += Math.round(STEP * (this.left > 0.4 ? speed : 1));
      const done = Math.floor((Math.min(at, from) - REACH) / BLOCK) - 6;
      if (done > 800) { // Forget what is over, in whole blocks.
        input = input.slice(done * BLOCK);
        quiet = quiet.slice(done);
        judged -= done * BLOCK;
        at -= done * BLOCK;
      }
      return out;
    },
  };
}
