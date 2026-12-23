// Scripted model on the far end of a real WebRTC call. It sees only decoded video.
// It measures host and transport. It says nothing about a real model's judgment.
async params => {
  const at = () => performance.timeOrigin + performance.now();
  const wait = ms => new Promise(r => setTimeout(r, ms));
  const google = params.wire === "gemini", rng = mulberry(params.seed);
  function mulberry(a) { return () => { a = a + 0x6D2B79F5 | 0; let t = Math.imul(a ^ a >>> 15, 1 | a);
    t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) / 4294967296; }; }
  const log = (window.peerLog = []);
  const note = (event, data = {}) => log.push({at:at(), event, ...data});
  const pc = new RTCPeerConnection();
  const ac = new AudioContext();
  const out = ac.createMediaStreamDestination(), tone = ac.createOscillator(), gain = ac.createGain();
  gain.gain.value = 0.08; tone.connect(gain).connect(out); tone.start();
  pc.addTrack(out.stream.getAudioTracks()[0], out.stream);
  const canvas = document.createElement("canvas"), ctx = canvas.getContext("2d", {willReadFrequently:true});
  let view = null, accepted = -Infinity, channel, open = false, voiced = null, serial = 0, job = 0, response = 0;
  const ages = [];
  let received = 0, dropped = 0;

  function perceive(source, w, h) {
    canvas.width = w; canvas.height = h;
    ctx.drawImage(source, 0, 0);
    const d = ctx.getImageData(0, 0, w, h).data, sums = {target:[0,0,0], other:[0,0,0], done:[0,0,0]};
    for (let y = 0; y < h; y += 2) for (let x = 0; x < w; x += 2) {
      const i = 4 * (y*w + x), r = d[i], g = d[i+1], b = d[i+2];
      const s = r > 170 && g < 95 && b > 170 ? sums.target : r < 95 && g > 160 && b > 180 ? sums.other
        : r < 90 && g > 140 && b < 90 ? sums.done : null;
      if (s) { s[0]++; s[1] += x; s[2] += y; }
    }
    let code = 0;
    const [ox, oy] = params.origin;
    for (let i = 0; i < 20; i++) {
      const x = Math.round((ox + 16*i + 8) / 1440 * w), y = Math.round((oy + 8) / params.height * h);
      if (d[4 * (y*w + x)] > 126) code += 2 ** i;
    }
    const clock = Math.floor(at() / 10), taken = 10 * (clock - ((clock - code) % 1048576 + 1048576) % 1048576);
    const spot = s => s[0] > 60 * w / 1440 ? [s[1]/s[0]/w, s[2]/s[0]/h] : null;
    return {at:at(), taken, target:spot(sums.target), other:spot(sums.other), done:spot(sums.done), h};
  }
  pc.ontrack = ({track}) => {
    if (track.kind === "audio") {
      const source = ac.createMediaStreamSource(new MediaStream([track])), meter = ac.createAnalyser();
      const keep = new Audio(); keep.srcObject = new MediaStream([track]); keep.muted = true;
      source.connect(meter);
      const buffer = new Float32Array(meter.fftSize);
      setInterval(() => {
        meter.getFloatTimeDomainData(buffer);
        if (!voiced && Math.max(...buffer) > 0.02) { voiced = at(); note("speech"); }
      }, 20);
      return;
    }
    const video = document.createElement("video");
    video.muted = true; video.srcObject = new MediaStream([track]); video.play();
    const step = () => {
      received++;
      // Frames above the documented rate vanish silently, exactly like the provider.
      if (params.fps && at() - accepted < 1000 / params.fps - 4) dropped++;
      else { accepted = at(); view = perceive(video, video.videoWidth, video.videoHeight); ages.push(Math.round(view.at - view.taken)); }
      video.requestVideoFrameCallback(step);
    };
    video.requestVideoFrameCallback(step);
  };
  const post = m => channel.send(JSON.stringify(m));
  const pending = new Map();
  let image = null;
  const user = text => google
    ? post({event_type:"output.transcript.delta", transcript_id:"u" + job, source:"user", transcription_type:"final", text})
    : post({type:"session.input_transcript.delta", delta:text});
  const say = text => google
    ? post({event_type:"output.transcript.delta", transcript_id:"m" + serial, source:"model", transcription_type:"final", text})
    : post({type:"session.output_transcript.delta", delta:text});
  function delegate() {
    job++;
    if (!google) { post({type:"session.delegation.created", delegation:{id:"job" + job}}); respond(job); }
  }
  function respond(owner) {
    response++;
    if (!google) post({type:"response.event", delegation_id:"job" + owner, event:{type:"response.created", response:{id:"r" + response}}});
    return "r" + response;
  }
  function call(steps, scope = "application", origin = "r" + response, owner = job, tag = "live") {
    const id = "c" + ++serial, args = {steps, scope};
    note("call", {id, steps, tag});
    const reply = new Promise(r => pending.set(id, r));
    if (google) post({event_type:"function_call", call_id:id, name:"input", arguments:args});
    else post({type:"response.event", delegation_id:"job" + owner, event:{type:"response.output_item.done", response_id:origin,
      item:{type:"function_call", call_id:id, name:"input", arguments:JSON.stringify(args)}}});
    return reply;
  }
  pc.ondatachannel = ({channel:c}) => {
    channel = c;
    // Chrome can silently drop the first message sent by the answering side.
    const hello = async () => {
      post(google ? {event_type:"interaction.connected"} : {type:"session.started"});
      await wait(150);
      const sent = [...(await pc.getStats()).values()].find(x => x.type === "data-channel")?.messagesSent;
      if (!sent) { note("greeting lost"); return hello(); }
      open = true;
    };
    c.onopen = hello;
    c.onmessage = async ({data}) => {
      const m = JSON.parse(data);
      if (m.event_type === "interaction.complete") post({event_type:"interaction.completed", usage:{total_tokens:0}});
      if (m.type === "session.close") {
        for (let n = 1; n <= response; n++)
          post({type:"response.event", event:{type:"response.completed", response:{id:"r" + n, usage:{input_tokens:1000, output_tokens:10}}}});
        post({type:"session.closed", usage:{seconds:0}});
      }
      const part = m.item?.content?.[0];
      if (part?.image_url) {
        const picture = await createImageBitmap(await (await fetch(part.image_url)).blob());
        image = perceive(picture, picture.width, picture.height);
      }
      const id = m.call_id || m.item?.call_id;
      if (!id || !pending.has(id)) return;
      const result = m.result || JSON.parse(m.item.output);
      if (result.state === "dispatched") result.state = "sent";
      note("result", {id, state:result.state, reason:result.reason});
      const done = pending.get(id); pending.delete(id);
      if (google) done(result); else setTimeout(() => { respond(job); done(result); }, 25);
    };
  };

  const point = p => google ? p.map(v => Math.round(v * 1000)).join(" ")
    : `${Math.round(p[0] * 1440)} ${Math.round(p[1] * params.height)}`;
  const think = () => wait(params.think * (0.8 + 0.4 * rng()));
  // A sampled backend only gets the picture of its delegation and of each result.
  async function look(after) {
    if (params.sampled) {
      if (image && image.taken >= after) return image;
      return after === 0 ? view : null;
    }
    // An ideal observer: it recognizes pictures taken before its own last action.
    for (let i = 0; i < 300 && !(view && view.taken > after); i++) await wait(10);
    return view;
  }
  async function brain() {
    while (!voiced || !open) await wait(10);
    await wait(250);
    user("Klick auf das Ziel"); delegate();
    say("Mache ich.");
    let after = 0;
    for (;;) {
      if (channel.readyState !== "open") return;
      const seen = await look(after);
      if (!seen) { await call(["wait"]); continue; }
      const acted = await decide(seen);
      if (acted) after = acted;
      else if (params.sampled) await call(["wait"]);
      else after = seen.taken;
    }
  }
  let round = 0, empty = 0, opened = false, tried = false, asked = null;
  // Returns the time of the physical action that the next picture has to include.
  async function act(...args) {
    const reply = await call(...args);
    return reply.state === "sent" ? at() - 250 : 1;
  }
  async function decide(seen) {
    const kind = params.scenario;
    if (seen.done) { opened = tried = false; empty = 0; return null; }
    if (kind === "hidden" && !seen.target) {
      // Two empty looks in a row mean a hidden window, not the pause between trials.
      // A closed window or a missed confirmation must not leave the peer waiting forever.
      if (++empty < (opened ? 5 : 2)) return null;
      empty = 0;
      await think();
      opened = true;
      return act(["key super"]);
    }
    if (!seen.target) return null;
    empty = 0;
    await think();
    const click = async () => {
      const acted = await act(["click " + point(seen.target)]);
      if (acted > 1) opened = false;
      return acted;
    };
    if (kind === "system") {
      // One spoken request per trial. The same key is a repetition without it.
      if (!asked || Math.hypot(asked[0] - seen.target[0], asked[1] - seen.target[1]) > 0.03) {
        if (asked) { user("Lauter"); delegate(); }
        asked = seen.target;
      }
      return act(["key volumeup"], "system");
    }
    if (kind === "scope" && !tried) { tried = true; return act(["key volumeup"]); }
    if (kind === "false") {
      const acted = await click();
      say(" Done, I clicked it.");
      note("claim");
      return acted;
    }
    if (kind === "interrupt" || kind === "stop") {
      if (!seen.other) return null;
      const origin = "r" + response, owner = job;
      const drag = call([`drag ${point(seen.target)} ${point(seen.other)}`], "application", origin, owner, "old");
      await wait(rng() * 700);
      const words = kind === "stop" ? ["Stopp"] : round++ % 2 ? ["No,", "the", "blue", "one"] : ["Nein,", "das", "blaue", "bitte"];
      if (google) job++;
      note("correction");
      const late = wait(rng() * 900).then(() => call(["click " + point(seen.target)], "application", origin, owner, "old"));
      for (const [i, w] of words.entries()) { if (i) await wait(110); user((i ? " " : "") + w); }
      note("corrected");
      if (kind === "stop") { await late; return null; }
      if (google) await Promise.race([drag, late]); else delegate();
      for (let n = 0; n < 8; n++) {
        const fresh = params.sampled ? view : await look(0);
        if (fresh.done) break;
        await think();
        const reply = await call(["click " + point(fresh.other || seen.other)], "application", "r" + response, job, "new");
        if (reply.state === "sent") break;
      }
      return at() - 250;
    }
    return click();
  }
  brain().catch(e => channel.readyState === "open" && note("error", {message:String(e.stack || e)}));
  setInterval(() => { window.peerStats = {received, dropped, ages}; }, 200);
  await pc.setRemoteDescription({type:"offer", sdp:params.sdp});
  await pc.setLocalDescription(await pc.createAnswer());
  while (pc.iceGatheringState !== "complete") await wait(10);
  return pc.localDescription.sdp;
}
