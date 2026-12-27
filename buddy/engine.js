// Provider-neutral live host. An adapter only translates one provider's transport.
//
// adapter(config, media, emit) returns
//   boundaries  true when `begin` marks every model response start. Its `picture` says that
//               the response gets a snapshot taken at that very moment
//   grid        coordinate grid of the model, null for video pixels
//   pace        milliseconds between transmitted frames, null for damage driven
//   open(), close(), result(call, payload, image), cancel(calls)
//   still       optional, waits this long after an input and until the screen rests
//   look(image)  only for turn-based models: start a turn for a changed screen
//   show(image)  only for turn-based models: add a sharp picture without a turn
// and emits ready, heard, speech, begin, call, idle, usage, closed and error.
//
// Media never waits for a tool. Generations, scope, scene checks and stop stay here.
async (params, adapter, speech, early) => {
  const now = () => performance.now();
  const ac = window.micContext || new AudioContext();
  await ac.resume();
  const voice = ac.createMediaStreamDestination();
  const canvas = document.createElement("canvas");
  canvas.width = 1440;
  canvas.height = params.height || 900;
  const ctx = canvas.getContext("2d", {alpha:false, willReadFrequently:true});
  const tiles = params.tiles || [[0, 0, canvas.width, canvas.height]];
  const stats = (window.stats = {
    timeOrigin:performance.timeOrigin, frames:0, sent:0, spoken:"", heard:"", requests:0, actions:0, waits:0, bytes:0,
    audio:0, monitors:tiles.length, late:0, retargeted:0, claims:[], history:[], corrections:[],
  });
  const trace = window.debugTrace;
  let closing = false, epoch = 0;

  // Screen --------------------------------------------------------------
  const visible = new Set(), missing = new Set(params.missing);
  // A monitor without a picture holds up nothing. It joins with its first frame.
  const joined = tiles.map((_, i) => missing.has(i) ? Infinity : -Infinity);
  // When the capture took the frame that each monitor shows now, in its own time.
  const drawn = tiles.map(() => -Infinity);
  stats.missing = [...missing];
  for (const index of missing) {
    const [x, y, w, h] = tiles[index];
    ctx.fillStyle = "#202020";
    ctx.fillRect(x, y, w, h);
    ctx.fillStyle = "#ffffff";
    ctx.font = "20px sans-serif";
    ctx.textAlign = "center";
    ctx.fillText("No picture from this screen yet", x + w / 2, y + h / 2, w);
  }
  // One rectangle per tile hides Buddy's own window from everything that reads the
  // canvas. What lies under it is kept, because a screen at rest sends no new frame.
  const covers = [...(window.covered || params.mask || [])], under = [];
  function hide(index) {
    under[index] = covers[index] && ctx.getImageData(...covers[index]);
    if (!covers[index]) return;
    ctx.fillStyle = "#808080";
    ctx.fillRect(...covers[index]);
  }
  // The glow lies at the edge of a monitor. It must neither reach a model nor look like a
  // change of the screen, so the outermost pixels stay grey.
  function frame([x, y, w, h], place) {
    const edge = Math.max(1, Math.ceil(4 * w / (place?.[2] || w)));
    ctx.strokeStyle = "#808080";
    ctx.lineWidth = edge;
    ctx.strokeRect(x + edge / 2, y + edge / 2, w - edge, h - edge);
  }
  window.cover = rects => tiles.forEach((_, i) => {
    if (under[i]) ctx.putImageData(under[i], covers[i][0], covers[i][1]);
    covers[i] = rects?.[i];
    hide(i);
  });
  const hidden = (x, y) => covers.some(r => r && x >= r[0] && x < r[0] + r[2] && y >= r[1] && y < r[1] + r[3]);
  const decoders = tiles.map((rect, index) => {
    const decoder = new VideoDecoder({
      output: picture => {
        ctx.drawImage(picture, ...rect);
        drawn[index] = picture.timestamp;
        picture.close();
        frame(rect, params.places?.[index]);
        hide(index);
        visible.add(index);
        if (missing.delete(index)) {
          stats.missing = [...missing];
          joined[index] = now();
        }
        if (visible.size + missing.size === tiles.length) stats.frames++;
      },
      error: e => (stats.error = e.message),
    });
    decoder.configure({codec:"vp8", optimizeForLatency:true});
    return decoder;
  });
  window.push = p => decoders[p.index ?? 0].decode(new EncodedVideoChunk({
    type:p.key ? "key" : "delta", timestamp:p.ts,
    data:Uint8Array.from(atob(p.v), x => x.charCodeAt(0)),
  }));

  // The scene the model could have seen, at half resolution.
  const small = document.createElement("canvas");
  small.width = canvas.width / 2;
  small.height = Math.floor(canvas.height / 2);
  const gray = small.getContext("2d", {willReadFrequently:true});
  function scene() {
    gray.drawImage(canvas, 0, 0, small.width, small.height);
    const rgba = gray.getImageData(0, 0, small.width, small.height).data;
    const out = new Uint8Array(rgba.length / 4);
    // Different weights keep equally bright but differently colored targets apart.
    for (let i = 0; i < out.length; i++)
      out[i] = (rgba[4*i]*3 + rgba[4*i+1]*4 + rgba[4*i+2]) >> 3;
    return {at:now(), pixels:out};
  }
  // Dense host views carry the motion. `sent` marks what the provider received.
  const views = [];
  // When the model was first sent a picture of each monitor.
  const pictured = tiles.map((_, i) => missing.has(i) ? Infinity : -Infinity);
  function remember(sent) {
    if (sent) for (const i of tiles.keys()) if (!missing.has(i)) pictured[i] = Math.min(pictured[i], now());
    views.push(Object.assign(scene(), {sent, drawn:[...drawn]}));
    while (views.length > (params.views ?? 40)) views.shift();
  }

  const R = params.radius ?? 8, W = small.width, H = small.height;
  function distance(a, ax, ay, b, bx, by, limit, stride = 1) {
    let sum = 0;
    for (let y = -R; y <= R; y += stride) {
      for (let x = -R; x <= R; x += stride)
        sum += Math.abs(a[(ay+y)*W + ax+x] - b[(by+y)*W + bx+x]);
      if (sum > limit) return Infinity;
    }
    return sum;
  }
  const AREA = (2*R + 1) ** 2, SPARSE = (Math.floor(2*R / 4) + 1) ** 2;
  const inside = (x, y) => x >= R && y >= R && x < W-R && y < H-R;
  const contrast = (a, x, y) => {
    let mean = 0, spread = 0;
    for (let j = -R; j <= R; j++) for (let i = -R; i <= R; i++) mean += a[(y+j)*W + x+i];
    mean /= AREA;
    for (let j = -R; j <= R; j++) for (let i = -R; i <= R; i++) spread += Math.abs(a[(y+j)*W + x+i] - mean);
    return spread / AREA;
  };
  const flat = (a, x, y) => contrast(a, x, y) < 6;
  // Find the pointed patch of one view near a place in another one.
  // A missing, plain or ambiguous match is null, never a guess.
  function find(a, x, y, b, cx, cy, reach) {
    const tile = tiles.find(([l,t,w,h]) => 2*x >= l && 2*x < l+w && 2*y >= t && 2*y < t+h);
    if (!tile) return null;
    const [l, t, w, h] = tile.map(v => Math.floor(v / 2));
    const x0 = Math.max(l+R, cx-reach), x1 = Math.min(l+w-R-1, cx+reach);
    const y0 = Math.max(t+R, cy-reach), y1 = Math.min(t+h-R-1, cy+reach);
    const coarse = [];
    for (let j = y0; j <= y1; j += 2) for (let i = x0; i <= x1; i += 2) {
      const d = distance(a, x, y, b, i, j, SPARSE * 26, 4);
      if (d < Infinity) coarse.push([d, i, j]);
    }
    coarse.sort((p, q) => p[0] - q[0]);
    const found = [];
    for (const [, i, j] of coarse.slice(0, 24))
      for (let dy = -1; dy <= 1; dy++) for (let dx = -1; dx <= 1; dx++)
        if (inside(i+dx, j+dy)) found.push([distance(a, x, y, b, i+dx, j+dy, Infinity) / AREA, i+dx, j+dy]);
    found.sort((p, q) => p[0] - q[0]);
    const best = found[0];
    if (!best || best[0] > 9) return null;
    const rival = found.find(f => Math.hypot(f[1]-best[1], f[2]-best[2]) > R);
    if (rival && rival[0] < best[0] * 1.6 + 2) return null;
    return {x:best[1], y:best[2]};
  }
  // Follow the patch through every later view. Only continuous motion counts.
  function follow(view, x, y, current) {
    if (!inside(x, y) || flat(view.pixels, x, y)) return null;
    const path = [{at:view.at, x, y}];
    let lost = 0;
    for (const next of [...views.filter(v => v.at > view.at), current]) {
      const last = path.at(-1);
      const reach = Math.min(90, 12 + Math.ceil((next.at - last.at) * 0.35));
      const spot = find(view.pixels, x, y, next.pixels, last.x, last.y, reach);
      if (spot) { path.push({at:next.at, ...spot}); lost = 0; }
      else if (next === current || ++lost > 1) return null;
    }
    return path;
  }
  // `seen` is the view in which the pointed place itself was seen, if that was a later one.
  function track(view, x, y, current, seen = view) {
    const path = follow(view, x, y, current);
    if (!path) return null;
    if (seen !== view) {
      const before = path.findLast(p => p.at <= seen.at), after = path.find(p => p.at >= seen.at);
      const part = (seen.at - before.at) / (after.at - before.at || 1);
      const dx = Math.round(x - before.x - part * (after.x - before.x));
      const dy = Math.round(y - before.y - part * (after.y - before.y));
      for (const p of path) { p.x += dx; p.y += dy; }
      // What lay here shows how far things moved until then. What was meant came from as far
      // away. It counts only if it really looks the same where it was seen and where it is now.
      const [from] = path, to = path.at(-1), here = tileAt(2 * x, 2 * y);
      if ([from, to].some(p => !inside(p.x, p.y) || tileAt(2 * p.x, 2 * p.y) !== here)) return null;
      const detail = contrast(view.pixels, from.x, from.y), limit = Math.min(15, detail / 2);
      const apart = (v, a, b) => distance(view.pixels, from.x, from.y, v.pixels, a, b, Infinity) / AREA;
      if (detail < 6 || apart(seen, x, y) > limit || apart(current, to.x, to.y) > limit) return null;
    }
    const end = path.at(-1), back = path.findLast(p => end.at - p.at >= 200) || path[0];
    const dt = Math.max(1, end.at - back.at);
    // One step that makes up most of the way is a jump or a lookalike. It says
    // nothing about speed, so leading it would press an empty place.
    const steps = path.slice(1).map((p, i) => Math.hypot(p.x - path[i].x, p.y - path[i].y));
    const way = steps.reduce((a, b) => a + b, 0);
    if (way > 2 && Math.max(...steps) > 0.5 * way) return null;
    const vx = (end.x - back.x) / dt, vy = (end.y - back.y) / dt, speed = Math.hypot(vx, vy);
    // An object that just stopped or turned is pressed where it is, without a lead.
    const late = path.findLast(p => end.at - p.at >= 90);
    if (late && late.at > back.at) {
      const expected = speed * (end.at - late.at);
      const along = ((end.x - late.x) * vx + (end.y - late.y) * vy) / (speed || 1);
      if (expected >= 2 && along < 0.3 * expected) return {x:end.x, y:end.y, vx:0, vy:0};
    }
    return {x:end.x, y:end.y, vx, vy};
  }

  // A monitor that only just joined was still dark when the model chose its target.
  const horizon = () => params.horizon ?? Math.max(1500, 2.2 * (adapter.pace || 0));
  // Without response boundaries nobody knows how old an answer is. Only one that comes
  // after a refusal is provably newer, so the first input on a late monitor is refused.
  const reminded = [...pictured];
  const tileAt = (x, y) => tiles.findIndex(([l, t, w, h]) => x >= l && x < l+w && y >= t && y < t+h);
  function unseen(c, response, x, y) {
    const index = tileAt(x, y);
    if (missing.has(index)) return "There is no picture of that monitor yet. Act only on monitors that show one.";
    // The answer comes with the time of the still picture it was made from.
    if (Number.isFinite(c.stamps?.[index])) return null;
    const early = response?.picture ? joined[index] > response.at
      : pictured[index] > (response?.at || c.at) - horizon() || (!adapter.boundaries && c.at < reminded[index]);
    if (!early) return null;
    if (pictured[index] < Infinity && reminded[index] === Infinity) reminded[index] = now() + (params.quiet ?? 250);
    return "There was no picture of that monitor when you chose the target. Look at it now, then decide again.";
  }
  // The worker moves a drag in twelve steps, and each of them reaches what lies there.
  // Between two monitors it goes the straight way over the desktop, as `monitors.route` does.
  function path(x, y, x2 = x, y2 = y) {
    const straight = Array.from({length:13}, (_, i) => [x + (x2 - x) * i / 12, y + (y2 - y) * i / 12]);
    const find = (a, b) => tiles.findIndex(([l, t, w, h]) => a >= l && a < l + w && b >= t && b < t + h);
    const from = find(x, y), to = find(x2, y2), places = params.places;
    if (!places || from < 0 || to < 0 || from === to) return straight;
    // Places that overlap are not known, so there is no way over the desktop.
    const [a, b] = [places[from], places[to]];
    if ([0, 1].every(k => Math.max(a[k], b[k]) < Math.min(a[k] + a[k + 2], b[k] + b[k + 2]))) return straight;
    const lies = (i, a, b) => {
      const [l, t, w, h] = tiles[i], [left, top, width, height] = places[i];
      return [left + (a - l) * width / w, top + (b - t) * height / h];
    };
    const start = lies(from, x, y), end = lies(to, x2, y2);
    return straight.map((point, i) => {
      if (i === 0 || i === 12) return point;
      const at = [0, 1].map(k => start[k] + (end[k] - start[k]) * i / 12);
      let best = null;
      for (const [n, [left, top, width, height]] of places.entries()) {
        const a = Math.min(Math.max(at[0], left), left + width - 1), b = Math.min(Math.max(at[1], top), top + height - 1);
        const far = Math.hypot(a - at[0], b - at[1]);
        if (!best || far < best.far) best = {n, a, b, far};
      }
      const [l, t, w, h] = tiles[best.n], [left, top, width, height] = places[best.n];
      return [l + (best.a - left) * w / width, t + (best.b - top) * h / height];
    });
  }

  // Which response saw which frames. Calls without a response use their arrival.
  const responses = new Map();
  let doubted = null;
  // The view with the picture that the planner got of a monitor, or the first one after it.
  // Buddy's own window can come or go without a new frame, so the start of the answer counts.
  function pictureOf(index, stamp, seen) {
    const first = views.find(v => v.drawn[index] >= stamp);
    return first && (views.findLast(v => v.drawn[index] === first.drawn[index] && v.at <= seen) || first);
  }
  function aim(step, seen, stamps) {
    const match = /^(click|double|rightclick|scroll|drag)\s+(\d+(?:\.\d+)?)\s+(\d+(?:\.\d+)?)(.*)$/.exec(step);
    if (!match || (params.targeting ?? "follow") === "none") return {step};
    const x = Number(match[2]) >> 1, y = Number(match[3]) >> 1;
    if (!inside(x, y)) return {step};
    const index = tileAt(Number(match[2]), Number(match[3])), stamp = stamps?.[index];
    const still = Number.isFinite(stamp) ? pictureOf(index, stamp, seen) : null;
    // The video has nothing newer than the still picture, so nothing is known to have moved.
    if (Number.isFinite(stamp) && !still) return {step};
    const begun = still ? seen : 0;
    if (still) seen = still.at;
    const received = still ? [still] : views.filter(v => v.sent && v.at <= seen).reverse();
    if (!received.length) return {step};
    // Pictures from before the last input are no longer the model's view. This keeps
    // a page scrolled by the model itself from being followed.
    // A turn-based model may answer sooner than it could have read any picture of that
    // input's effect. It then still aimed from an earlier one.
    const own = stats.acted || 0;
    const informed = !adapter.look || received.some(v =>
      v.at >= own + (params.effect ?? 400) && v.at <= seen - (params.quick ?? 800));
    const oldest = Math.max(seen - horizon(), informed ? own : 0);
    const candidates = received.filter((v, i) => i === 0 || v.at >= oldest);
    const current = scene();
    const differs = v => distance(v.pixels, x, y, current.pixels, x, y, Infinity) / AREA > 7;
    const changed = candidates.filter(differs);
    const why = {views:candidates.length, changed:changed.length, span:Math.round(seen - candidates.at(-1).at)};
    if (!changed.length) return {step, why};
    why.since = Math.round(seen - changed[0].at);
    why.acted = stats.acted && Math.round(seen - stats.acted);
    // A model needs time to decide. Any picture that was current during that time may
    // be the one it aimed at, except those before its own last input took effect.
    const react = params.react ?? 1200, ready = (stats.acted || 0) + (params.effect ?? 400);
    // Asking for the same place again after a newer picture settles changes the model
    // could see when it was refused. Pictures still under way then do not count.
    // The third request passes in any case, or a playing video could never be clicked.
    const again = doubted && Math.hypot(x - doubted.x, y - doubted.y) <= 6 &&
      seen - doubted.at < 10000 && Math.max(begun, received[0].at) > doubted.at ? doubted : null;
    doubted = null;
    const insisted = again?.count > 1;
    const stable = !changed.some(v => v === candidates[0] || (v.at >= ready &&
      candidates[candidates.indexOf(v) - 1].at > Math.max(seen - react, again?.known ?? 0)));
    const doubt = (reason, extra) => {
      if (insisted) return {step, why:{...why, ...extra, insisted}};
      // A backend that only gets pictures with results receives a current one now.
      const known = sharp() ? now() : views.findLast(v => v.sent).at - (params.transit ?? 250);
      doubted = {x, y, at:now(), known, count:(again?.count || 0) + 1};
      return {reason, why:{...why, ...extra}};
    };
    const CHANGED = "The target changed or moved after your view. Look at the current screen and aim again.";
    if (params.targeting === "guard" || match[1] === "drag") return stable ? {step, why} : doubt(CHANGED);
    // An object crossing the pointed place is trackable from several views. The model
    // aims at its middle, so the middle of the first unbroken run is the best view.
    // The known picture is the right view, but a poor frame can not be followed. Then one
    // from shortly before shows how the place has moved since.
    // Where that picture is plain, there was nothing to follow.
    const run = [], from = !still ? changed : flat(still.pixels, x, y) ? []
      : views.filter(v => v.at <= still.at && v.at > still.at - 300).reverse();
    for (const view of from) {
      const spot = track(view, x, y, current, still || view);
      if (spot) run.push(spot);
      if (spot ? still : run.length) break;
    }
    const spot = run[(run.length - 1) >> 1];
    Object.assign(why, {stable, tracked:run.length, speed:spot && Math.round(2000 * Math.hypot(spot.vx, spot.vy))});
    // Stable since the newest view: only an object still in motion overrides the
    // place itself, since the model may already have seen what is there now.
    if (stable && !(spot && Math.hypot(spot.vx, spot.vy) > 0.01)) return spot
      ? doubt("Something else took the place of an object that moved. Look at the current screen and aim again.") : {step, why};
    if (!spot) return doubt(CHANGED);
    // Lead by the known delay between this picture and the physical press.
    const lead = params.lead ?? 150;
    const on = ([l, t, w, h], a, b) => a >= l && a < l + w && b >= t && b < t + h;
    let px = Math.round(2 * (spot.x + spot.vx * lead)), py = Math.round(2 * (spot.y + spot.vy * lead));
    // A lead never leaves the monitor the object is on.
    if (index < 0 || !on(tiles[index], px, py)) { px = 2 * spot.x; py = 2 * spot.y; }
    const moved = [px - Number(match[2]), py - Number(match[3])];
    if (Math.hypot(...moved) < 3) return {step, why};
    stats.retargeted++;
    // Positions that came with decimals keep them.
    const digits = match[2].split(".")[1]?.length || 0;
    return {step:`${match[1]} ${px.toFixed(digits)} ${py.toFixed(digits)}${match[4]}`, moved, why};
  }

  // The end of the session, which the user can move.
  let ending = 0;
  function until(at) {
    stats.deadline = at;
    clearTimeout(ending);
    ending = setTimeout(() => cease("timeout"), Math.max(0, at - now()));
  }
  window.extend = seconds => {
    if (closing || !stats.deadline) return null;
    until(stats.deadline + seconds * 1000);
    return (stats.deadline - now()) / 1000;
  };

  // Speech and human control --------------------------------------------
  const {plain} = speech;
  const utterances = new Map();
  let lastHeard = -Infinity, correcting = false, quarantine = null, phrase = {id:null, text:"", marks:0}, turn = 0;
  function heard({id = "", text, replace = false}) {
    // Separate utterances may arrive in one stream without a space between them.
    const paused = now() - lastHeard > 700;
    const old = utterances.get(id) || "";
    utterances.set(id, replace ? text : old + (paused ? " " : "") + text);
    stats.heard = [...utterances.values()].join(" ");
    if (phrase.id !== id || (paused && !replace)) {
      phrase = {id, text:"", marks:0};
      turn++;
    }
    phrase.text = replace ? text : phrase.text + text;
    lastHeard = now();
    looks.quiet = 0;
    const marks = speech.marks(plain(phrase.text));
    if (marks > phrase.marks) correct();
    phrase.marks = Math.max(phrase.marks, marks);
  }
  function correct() {
    epoch++;
    correcting = true;
    if (!adapter.boundaries) {
      quarantine = {until:Infinity};
      superseded = {until:Infinity, places:recent.filter(r => now() - r.at < 5000).map(r => r.place)};
    }
    window.interruptInput(epoch);
    stats.corrections.push({epoch, at:now()});
    trace?.event("correction", {epoch});
    const stale = queue.splice(0);
    if (running) stale.push(running);
    adapter.cancel?.(stale.map(c => c.id));
    for (const call of stale) if (call !== running) refuse(call, CORRECTED);
  }
  const CORRECTED = "The user corrected the task. Abandon this step. Use the newest request and the current screen.";
  // The rest of the correction is still being spoken. No earlier response knows it.
  // A lone stop ends the session once nothing else follows. Input is blocked already.
  function settled() {
    if (!correcting) return !closing;
    const words = plain(phrase.text), stop = speech.judge(words) === "stop";
    const tail = speech.tail(words) || [];
    const clear = !stop && speech.clear(tail);
    if (!clear && now() - lastHeard <= (params.settle ?? 600)) return false;
    correcting = false;
    if (stop) cease("voice");
    return !closing;
  }
  function begin({response:id, parent, picture}) {
    if (responses.has(id)) return;
    // Later responses of a delegated job still carry its original request.
    const origin = parent === undefined ? null : responses.get(parent);
    responses.set(id, {epoch:origin ? origin.epoch : settled() ? epoch : -1, at:now(), picture});
  }
  // A refusal delivered after the whole correction makes the next call provably newer.
  const held = [];
  function release() {
    if (closing || !settled() || !held.length) return;
    for (const [c, payload] of held.splice(0)) send(c, payload);
    // Later refusals do not extend the pause, or quick retries would never get through.
    if (quarantine?.until === Infinity) {
      quarantine.until = now() + (params.quiet ?? 250);
      superseded.until = quarantine.until + (params.doubt ?? 1500);
    }
  }
  setInterval(release, 40);

  // A turn-based model sees every frame but only decides when a turn starts. While a
  // task of the user is under way, a changed screen starts the next one. A model that
  // leaves several looks unanswered is done and sleeps until it acts or hears again.
  const looks = {idle:false, seen:null, since:0, quiet:0, at:0};
  function unlike(a, b) {
    let count = 0;
    for (let i = 0; i < a.length; i += 3) if (Math.abs(a[i] - b[i]) > 12 && ++count > 60) return true;
    return false;
  }
  function look() {
    if (closing || !stats.actions || running || queue.length || held.length || !settled()) return;
    if (looks.quiet >= (params.looks ?? 3) || now() - lastHeard < 700) return;
    // Calls and looks both start a turn. It ends with idle or after the usual thinking time.
    const last = Math.max(stats.done || 0, stats.called || 0, looks.at);
    if (!looks.idle && now() - last < (params.patience ?? 2500)) return;
    const current = scene();
    if (looks.seen && !unlike(looks.seen.pixels, current.pixels)) { looks.since = 0; return; }
    // Let the change finish drawing, so one look is enough.
    looks.since ||= now();
    if (now() - looks.since < (params.steady ?? 120)) return;
    if (!params.pictures && (stats.lastSent || 0) < looks.since) return;
    Object.assign(looks, {seen:current, since:0, idle:false, at:now()});
    looks.quiet++;
    stats.looks = (stats.looks || 0) + 1;
    trace?.event("look", {});
    adapter.look(params.pictures ? snapshot : null);
    if (params.pictures) remember(true);
  }
  function fresh(call) {
    if (adapter.boundaries) {
      const response = responses.get(call.response);
      return Boolean(response) && response.epoch === epoch;
    }
    if (quarantine) {
      // Without response boundaries only a call made after a refusal is provably newer.
      if (!settled() || now() < quarantine.until) return false;
      quarantine = null;
    }
    return call.epoch === epoch;
  }

  // Actions ---------------------------------------------------------------
  const queue = [], known = new Set();
  // Without response boundaries a slow answer to the old request can still arrive after
  // the quarantine. Right after a correction the corrected gesture has to be asked twice.
  const recent = [];
  let superseded = null;
  function place(c) {
    const step = c.args.steps.find(s => s !== "wait");
    const at = step && /^(?:click|double|rightclick|scroll|drag)\s+(\d+(?:\.\d+)?)\s+(\d+(?:\.\d+)?)/.exec(project(step));
    return at ? [Number(at[1]), Number(at[2])] : step;
  }
  const same = (a, b) => Array.isArray(a) && Array.isArray(b) ? Math.hypot(a[0] - b[0], a[1] - b[1]) < 24 : a === b;
  function outdated(target) {
    if (!superseded || !target) return false;
    if (now() > superseded.until) superseded = null;
    const index = superseded ? superseded.places.findIndex(p => same(p, target)) : -1;
    if (index < 0) return false;
    superseded.places = superseded.places.filter(p => !same(p, target));
    return true;
  }
  let running = null, repeats = 0;
  function send(call, payload, image) {
    if (closing) return;
    stats.done = now();
    if (adapter.look) looks.seen = views.findLast(v => v.sent) || null;
    adapter.result(call, payload, image);
    trace?.event("result", {call:call.id, payload});
  }
  // Models that get a sharp picture with each result instead of judging video alone.
  const sharp = () => adapter.images || Boolean(params.pictures && adapter.look);
  function refuse(call, reason, late = true, look = false) {
    if (late) stats.late++;
    stats.history.push({request:call.args, result:{state:"blocked", reason}, epoch:call.epoch, received:call.at, done:now()});
    if (!late) {
      if (look && sharp()) remember(true);
      send(call, {state:"blocked", reason}, look && sharp() ? snapshot : null);
      return;
    }
    held.push([call, {state:"blocked", reason}]);
    release();
  }
  function call(c) {
    if (closing || known.has(c.id)) return;
    known.add(c.id);
    looks.quiet = 0;
    looks.idle = false;
    stats.requests++;
    stats.called = now();
    Object.assign(c, {at:now(), epoch});
    trace?.event("request", {call:c.id, response:c.response, epoch, args:c.args});
    if (params.batches && stats.requests > params.batches) {
      stats.error = "batch limit";
      return cease("batch limit");
    }
    if (c.name !== "input" || !Array.isArray(c.args?.steps) || c.args.steps.some(s => typeof s !== "string"))
      return refuse(c, "Unsupported tool or arguments.", false);
    c.args.steps = c.args.steps.map(s => POINTER.test(s) ? s.trim().replace(/\s+/g, " ") : s);
    const target = place(c);
    if (!fresh(c)) {
      superseded?.places.push(target);
      return refuse(c, CORRECTED);
    }
    if (outdated(target)) {
      stats.late++;
      return refuse(c, "The user just corrected this step. Repeat it only if the newest request asks for it.", false);
    }
    if (c.args.steps.some(s => POINTER.test(s) && !exact(s)))
      return refuse(c, "Unsupported input or coordinates.", false);
    recent.push({at:now(), place:target});
    if (recent.length > 8) recent.shift();
    if (!stats.frames) return refuse(c, "No screen is available yet.", false);
    if (queue.length >= 3) return refuse(c, "Too many pending inputs. Wait for the results.", false);
    queue.push(c);
    drain();
  }
  // Everything that reaches the pointer must have been projected and checked here.
  // The worker is more lenient about spelling and would press unconverted numbers.
  const POINTER = /^\s*(?:click|double|rightclick|scroll|drag)(?!\p{L})/iu;
  const EXACT = /^(?:(?:click|double|rightclick)(?: \d+){2}|scroll(?: \d+){2} -?\d+|drag(?: \d+){4})$/;
  // Only positions that Buddy itself took from a sharp picture have decimals, always two.
  const PLACED = /^(?:(?:click|double|rightclick)(?: \d+\.\d\d){2}|scroll(?: \d+\.\d\d){2} -?\d+|drag(?: \d+\.\d\d){4})$/;
  const exact = s => (params.provider?.sharp ? PLACED : EXACT).test(s);
  function project(step) {
    if (!adapter.grid) return step;
    const match = /^(click|double|rightclick|scroll|drag)((?:\s+-?\d+)+)$/.exec(step);
    if (!match) return step;
    const n = match[2].trim().split(/\s+/).map(Number);
    const count = match[1] === "drag" ? 4 : 2;
    for (let i = 0; i < Math.min(count, n.length); i++) {
      const size = i % 2 ? canvas.height : canvas.width;
      if (n[i] < 0 || n[i] > adapter.grid) return step + " invalid";
      n[i] = Math.min(size - 1, Math.round(n[i] / adapter.grid * size));
    }
    return match[1] + " " + n.join(" ");
  }
  function prepare(c) {
    let steps = c.args.steps.map(project);
    if (c.args.scope !== "system" && steps.some(s => /^key (volumeup|volumedown|mute)$/i.test(s)))
      return {reason:"System audio keys affect every app. Find the control inside the requested app."};
    const response = adapter.boundaries ? responses.get(c.response) : null, seen = response?.at || c.at;
    for (const step of steps.filter(s => POINTER.test(s))) {
      const places = step.split(" ").slice(1).map(Number);
      for (const [x, y] of path(...places.slice(0, step.startsWith("drag") ? 4 : 2))) {
        const reason = unseen(c, response, x, y);
        if (reason) return {reason};
      }
    }
    let pointed = false, dismissed = false;
    for (const [i, step] of steps.entries()) {
      if (/^key escape$/i.test(step)) dismissed = true;
      if (!/^(click|double|drag|rightclick)\s/.test(step)) continue;
      if (pointed || dismissed) return {reason:"Inspect the new view before another click. One pointer target per call."};
      pointed = true;
      // Only a target the model already saw can be compared with its view.
      if (steps.slice(0, i).some(s => s !== "wait")) continue;
      const before = now(), aimed = aim(step, seen, c.stamps);
      stats.aiming = Math.max(stats.aiming || 0, now() - before);
      c.why = aimed.why;
      if (aimed.reason) return aimed;
      steps[i] = aimed.step;
      if (aimed.moved) c.moved = aimed.moved;
    }
    for (const step of steps) {
      if (!POINTER.test(step)) continue;
      const [x, y, x2, y2] = step.split(" ").slice(1).map(Number);
      if (hidden(x, y) || (step.startsWith("drag") && hidden(x2, y2)))
        return {reason:"Your own status window covers that place. Use another way, or ask the user to move the window."};
    }
    return {steps};
  }
  async function drain() {
    if (running || closing) return;
    const c = (running = queue.shift() || null);
    if (!c) return;
    try {
      const plan = fresh(c) ? prepare(c) : null;
      if (!plan) return refuse(c, CORRECTED);
      // A backend that only gets pictures with results needs one to aim again.
      if (plan.reason) return refuse(c, plan.reason, false, true);
      const frames = stats.frames, started = now();
      const result = await window.execute({steps:plan.steps, scope:c.args.scope, aim:c.args.aim, epoch:c.epoch, turn});
      if (closing) return;
      const dispatched = result.state === "dispatched";
      if (dispatched) plan.steps.every(s => s === "wait") ? stats.waits++ : stats.actions++;
      const sentAt = now();
      if (dispatched && !plan.steps.every(s => s === "wait")) stats.acted = sentAt;
      stats.history.push({request:{...c.args, steps:plan.steps}, result, epoch:c.epoch, moved:c.moved, why:c.why,
        received:c.at, started, done:sentAt, at:Number.isFinite(stats.end) ? sentAt - stats.end : null});
      const until = sentAt + 530;
      do await new Promise(r => setTimeout(r, 40));
      while (!closing && now() < until && (stats.frames === frames || now() - sentAt < 245));
      if (c.epoch !== epoch) {
        held.push([c, {state:"cancelled", reason:CORRECTED}]);
        return release();
      }
      // A result starts the next turn of a turn-based model. It waits until the effect is
      // drawn, so that this one turn can check it and already act on what follows.
      const pictures = !adapter.images && sharp();
      if ((pictures || adapter.still) && dispatched) await settle(sentAt, adapter.still);
      if (closing) return;
      if (c.epoch !== epoch) {
        held.push([c, {state:"cancelled", reason:CORRECTED}]);
        return release();
      }
      // A paced provider would otherwise judge the effect on its previous picture.
      while (!closing && !pictures && adapter.pace && params.hold !== false && c.epoch === epoch &&
             (stats.lastSent || 0) < sentAt && now() - sentAt < adapter.pace + 200)
        await new Promise(r => setTimeout(r, 30));
      const changed = stats.frames > frames;
      // Dispatch is not success. The model must judge the picture it now receives.
      // Every result starts a turn. The first refused repetition gets a picture to aim again.
      // After a second one in a row the model sleeps until the screen changes.
      const repeat = adapter.look && result.reason === "repeated input";
      repeats = repeat ? repeats + 1 : 0;
      const again = repeats > 1;
      const payload = again
        ? {state:"sent", repeated:true, next:"This input was already sent. Do not send it again. Say nothing and wait for the next [screen] message."}
        : repeat
        ? {state:"sent", repeated:true, next:"This input was already sent and is not sent twice. Look at the live screen. If the target is somewhere else now, aim there. Otherwise say nothing."}
        : dispatched
        ? {state:"sent", new_frame:changed, verified:false, next:adapter.look
          ? "Look at the live screen. If the request needs another action now, call input. Otherwise say nothing."
          : "Check the live screen before claiming any effect."}
        : result;
      if (pictures && !again) remember(true);
      send(c, payload, (pictures && !again) || (adapter.images && changed) ? snapshot : null);
      if (adapter.images && changed) remember(true);
    } finally {
      running = null;
      if (queue.length) drain();
    }
  }
  // At least `dwell` after the input and until nothing has moved for a moment.
  async function settle(since, dwell = params.dwell ?? 700) {
    let last = scene(), still = now();
    while (!closing && now() - since < dwell + 600) {
      await new Promise(r => setTimeout(r, 60));
      const current = scene();
      if (unlike(last.pixels, current.pixels)) { last = current; still = now(); }
      if (now() - since >= dwell && now() - still >= (params.steady ?? 120)) return;
    }
  }
  function snapshot(max) {
    for (const [width, q] of [[1440, 0.64], [1440, 0.4], [1440, 0.22], [1080, 0.3], [720, 0.3]]) {
      let source = canvas;
      if (width < canvas.width) {
        source = document.createElement("canvas");
        source.width = width;
        source.height = Math.round(canvas.height * width / canvas.width);
        source.getContext("2d").drawImage(canvas, 0, 0, source.width, source.height);
      }
      const url = source.toDataURL("image/jpeg", q);
      if (url.length + 512 <= max) {
        stats.picture = [width, q, url.length];
        return url;
      }
    }
    return null;
  }

  // One spot of the screen, enlarged and marked with a ring.
  function closeup(x, y, wide = false) {
    const [l, t, w, h] = tiles.find(([l, t, w, h]) => x >= l && x < l + w && y >= t && y < t + h) || [0, 0, canvas.width, canvas.height];
    const width = Math.min(wide ? 960 : 480, w), height = Math.min(wide ? 600 : 300, h), zoom = wide ? 1.5 : 2;
    const left = Math.max(l, Math.min(l + w - width, x - width / 2)), top = Math.max(t, Math.min(t + h - height, y - height / 2));
    const part = document.createElement("canvas");
    part.width = width * zoom;
    part.height = height * zoom;
    const pen = part.getContext("2d");
    pen.imageSmoothingQuality = "high";
    pen.drawImage(canvas, left, top, width, height, 0, 0, part.width, part.height);
    pen.strokeStyle = "#ff0000";
    pen.lineWidth = 3;
    pen.beginPath();
    pen.arc((x - left) * zoom, (y - top) * zoom, 26 * zoom, 0, 2 * Math.PI);
    pen.stroke();
    return part.toDataURL("image/jpeg", 0.85);
  }

  // Media -----------------------------------------------------------------
  function cease(reason) {
    if (closing) return;
    closing = true;
    // Also cancels a batch that is already moving the pointer.
    if (reason !== "finished") window.revoke();
    stats.stopped = reason;
    stats.stopTime = now();
    trace?.event("stop", {reason, heard:stats.heard, spoken:stats.spoken});
    trace?.end();
    window.mic?.getTracks().forEach(t => t.stop());
    feed.stop();
    voice.stream.getTracks().forEach(t => t.stop());
    document.querySelectorAll("audio").forEach(a => a.pause());
  }
  // Words the user typed or a button they pressed. They count like spoken ones.
  window.say = text => { if (!closing) adapter.say?.(text); };
  window.finish = (reason = "finished") => { cease(reason); adapter.close(); };
  if (window.mic) window.mic.getAudioTracks()[0].onended = () => cease("microphone");
  const play = async (b, mark) => {
    const source = ac.createBufferSource();
    source.buffer = await ac.decodeAudioData(Uint8Array.from(atob(b), x => x.charCodeAt(0)).buffer);
    source.connect(voice);
    source.onended = () => {
      stats[mark] = now();
      if (mark === "end" && params.second) setTimeout(() => {
        if (closing) return;
        stats.secondStart = now();
        play(params.second, "secondEnd");
      }, 20000);
    };
    source.start();
  };
  // What was said while the session was starting comes first, then the microphone itself.
  const direct = () => ac.createMediaStreamSource(window.mic).connect(voice);
  let line = params.early ? early() : null, fed = -Infinity;
  window.early = sound => {
    if (!line || closing) return false;
    const bytes = Uint8Array.from(atob(sound), c => c.charCodeAt(0));
    line.push(Float32Array.from(new Int16Array(bytes.buffer), v => v / 32768));
    fed = now();
    return true;
  };
  function catchUp() {
    // A context of its own rate, so that the pieces join without a gap.
    const old = new AudioContext({sampleRate:16000}), way = old.createMediaStreamDestination();
    ac.createMediaStreamSource(way.stream).connect(voice);
    const began = now(), late = line.left;
    let next = 0, empty = false, ended = false;
    fed = now();
    const timer = setInterval(() => {
      if (closing || !line) return finish();
      while (next < old.currentTime + 0.15) {
        const piece = line.next();
        empty = !piece;
        if (empty) break;
        const buffer = old.createBuffer(1, piece.length, 16000), node = old.createBufferSource();
        buffer.copyToChannel(piece, 0);
        node.buffer = buffer;
        node.connect(way);
        next = Math.max(next, old.currentTime + 0.03);
        node.start(next);
        next += piece.length / 16000;
      }
      // The change to the microphone itself falls into a pause, where nobody hears it.
      if (line.left < 0.25 && line.rests) return finish();
      if (!empty || now() - fed < 500) return;
      // Nothing more comes. A little silence pushes the last sound out.
      if (ended) return finish();
      ended = true;
      line.push(new Float32Array(1600));
    }, 20);
    function finish() {
      clearInterval(timer);
      line = null;
      if (closing) return void old.close();
      trace?.event("caught.up", {late:Math.round(1000 * late), ms:Math.round(now() - began)});
      direct();
      setTimeout(() => old.close(), 1000);
    }
  }
  // The user does not want to be heard, so what waits is forgotten too.
  window.unheard = () => { line = null; };
  const stream = canvas.captureStream(0);
  const feed = stream.getVideoTracks()[0];
  feed.contentHint = "detail";
  trace?.record("microphone", voice.stream.getAudioTracks()[0]);
  trace?.record("screen", feed);
  function transmit() {
    if (closing || !stats.frames) return;
    ctx.drawImage(canvas, 0, 0, 1, 1, 0, 0, 1, 1);
    feed.requestFrame();
    stats.sent++;
    stats.lastSent = now();
    if (adapter.pace > 200 || !views.length || now() - views.at(-1).at > 55) remember(true);
  }
  // The recent microphone sound for a second listener: mono, 100 ms per block.
  function ear(rate = 16000) {
    const blocks = [], step = Math.round(ac.sampleRate / rate), size = rate / 10, node = ac.createScriptProcessor(4096, 1, 1);
    let rest = [], floor = 0.002;
    node.onaudioprocess = e => {
      const input = e.inputBuffer.getChannelData(0);
      for (let i = 0; i + step <= input.length; i += step) {
        let sum = 0;
        for (let j = 0; j < step; j++) sum += input[i+j];
        rest.push(sum / step);
      }
      while (rest.length >= size) {
        const samples = rest.splice(0, size), level = Math.sqrt(samples.reduce((a, v) => a + v*v, 0) / size);
        floor = level < floor ? level * 0.3 + floor * 0.7 : Math.min(0.01, floor * 1.01);
        blocks.push({at:now(), samples, loud:level > Math.max(0.004, 2.5 * floor)});
        if (blocks.length > 200) blocks.shift();
      }
    };
    ac.createMediaStreamSource(voice.stream).connect(node);
    node.connect(ac.createMediaStreamDestination());
    return {blocks, wav(from) {
      const samples = blocks.filter(b => b.at >= from).flatMap(b => b.samples), view = new DataView(new ArrayBuffer(44 + 2 * samples.length));
      const text = (at, s) => [...s].forEach((c, i) => view.setUint8(at + i, c.charCodeAt(0)));
      text(0, "RIFF"); view.setUint32(4, 36 + 2 * samples.length, true); text(8, "WAVEfmt ");
      view.setUint32(16, 16, true); view.setUint16(20, 1, true); view.setUint16(22, 1, true);
      view.setUint32(24, rate, true); view.setUint32(28, 2 * rate, true); view.setUint16(32, 2, true); view.setUint16(34, 16, true);
      text(36, "data"); view.setUint32(40, 2 * samples.length, true);
      samples.forEach((v, i) => view.setInt16(44 + 2*i, Math.max(-1, Math.min(1, v)) * 32767, true));
      let binary = "";
      const bytes = new Uint8Array(view.buffer);
      for (let i = 0; i < bytes.length; i += 32768) binary += String.fromCharCode(...bytes.subarray(i, i + 32768));
      return btoa(binary);
    }};
  }
  const media = {audio:voice.stream.getAudioTracks()[0], video:feed, offer:window.offer, plan:window.plan, hear:window.hear, look:window.look, tell:window.tell, ear, snapshot, closeup, trace,
    corrected:() => stats.corrections.at(-1)?.at ?? -Infinity,
    play: track => {
      trace?.record("reply", track);
      const audio = document.createElement("audio");
      audio.srcObject = new MediaStream([track]);
      audio.autoplay = true;
      document.body.appendChild(audio);
    }};
  const emit = async (type, data = {}) => {
    if (type === "closed") {
      stats.usage = data.usage || {};
      if (!closing) cease("provider");
      return;
    }
    if (type === "error") {
      trace?.event("provider.error", data);
      if (data.fatal !== false) stats.error = data.message || "provider error";
      return;
    }
    if (type === "usage") { // Also while closing. A delegated answer may still finish.
      stats.tokens = data.total ?? (stats.tokens || 0) + (data.tokens || 0);
      if (data.meter) stats.meter = data.meter; // Duplex bills by the second, not by token.
      return;
    }
    if (closing) return;
    if (type === "ready") {
      if (stats.ready) return;
      stats.ready = now();
      if (params.seconds) {
        until(now() + params.seconds * 1000);
      }
      if (params.audio) setTimeout(() => { stats.start = now(); play(params.audio, "end"); }, 550);
      else if (window.mic) line ? catchUp() : direct();
    } else if (type === "heard") heard(data);
    else if (type === "speech") {
      const before = speech.claims(stats.spoken);
      stats.spoken += data.text;
      // Recorded for scoring. An independent observer decides whether it was true.
      if (speech.claims(stats.spoken) > before) stats.claims.push({at:now(), actions:stats.actions, text:stats.spoken.slice(-120)});
    } else if (type === "begin") begin(data);
    else if (type === "call") call(data);
    else if (type === "idle") looks.idle = true;
    else if (type === "halt") {
      // A listener heard the user take something back that the transcript missed.
      window.interruptInput(++epoch);
      stats.corrections.push({epoch, at:now(), heard:data.heard});
      trace?.event("correction", {epoch, heard:data.heard});
    }
  };
  adapter = adapter(params.provider || {}, media, emit);
  if (adapter.look) setInterval(look, 60);
  if (adapter.show && params.pictures) {
    // A sharp picture when somebody starts to speak, and again while the screen changes
    // under the words. The transcript comes too late for it.
    const ear = ac.createAnalyser(), wave = new Float32Array(ear.fftSize);
    ac.createMediaStreamSource(voice.stream).connect(ear);
    let loud = -Infinity, shown = {at:-Infinity};
    setInterval(() => {
      if (closing || !stats.frames || !stats.ready) return;
      ear.getFloatTimeDomainData(wave);
      if (Math.max(...wave) < (params.voice ?? 0.03)) return;
      const starts = now() - loud > 1000;
      if (starts || (now() - shown.at > (params.reshow ?? 800) && unlike(shown.pixels, scene().pixels))) {
        remember(true);
        shown = views.at(-1);
        adapter.show(snapshot);
        stats.shown = (stats.shown || 0) + 1;
      }
      loud = now();
    }, 40);
  }
  stats.capabilities = {boundaries:adapter.boundaries, pace:adapter.pace, grid:adapter.grid};
  // Continuous providers get 15 frames per second, paced ones at most their documented rate.
  setInterval(() => {
    if (now() - (stats.lastSent || -Infinity) >= (adapter.pace || 60)) transmit();
    else if (adapter.pace > 200 && stats.frames && !closing && now() - (views.at(-1)?.at || 0) > 120) remember(false);
  }, adapter.pace ? 25 : 66);
  let lastSignal = now();
  setInterval(async () => {
    if (closing) return;
    if (window.micLevel) {
      stats.micDb = window.micLevel();
      if (stats.micDb > -80) lastSignal = now();
      stats.silent = now() - lastSignal > 8000;
    }
    if (adapter.info) stats.peer = {...adapter.info};
    for (const s of await adapter.stats?.() || []) {
      if (s.type === "outbound-rtp" && s.kind === "video") stats.bytes = s.bytesSent;
      if (s.type === "outbound-rtp" && s.kind === "audio") stats.micBytes = s.bytesSent;
      if (s.type === "inbound-rtp" && s.kind === "audio") stats.audio = s.bytesReceived;
    }
  }, 500);
  await adapter.open();
}
