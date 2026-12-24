async (params, speech) => {
  const pc = new RTCPeerConnection();
  const ac = window.micContext || new AudioContext();
  await ac.resume();
  const dst = ac.createMediaStreamDestination();
  pc.addTrack(dst.stream.getAudioTracks()[0], dst.stream);
  const tx = pc.addTransceiver("video", { direction: "sendonly" });
  const dc = pc.createDataChannel("oai-events");
  const canvas = document.createElement("canvas");
  canvas.width = 1440;
  canvas.height = params.height || 900;
  if (!params.local) document.body.appendChild(canvas);
  const ctx = canvas.getContext("2d", { alpha: false });
  // A damage-driven monitor can settle before the encoder requests its next frame.
  setInterval(() => ctx.drawImage(canvas, 0, 0), 120);
  const feed = canvas.captureStream(15).getVideoTracks()[0];
  feed.contentHint = "detail";
  const seen = new Set();
  const stats = (window.stats = {
    timeOrigin: performance.timeOrigin,
    frames: 0,
    spoken: "",
    heard: "",
    requests: 0,
    actions: 0,
    waits: 0,
    bytes: 0,
    audio: 0,
    claims: [],
    corrections: [],
    jobs: [],
    history: [],
  });
  // Voice is billed by the second, the delegated model by token. Two separate reports.
  const meter = {seconds:null, input_tokens:0, output_tokens:0, largest:0, pending:0};
  function bill({type, usage, event}) {
    if (type === "session.usage.updated") meter.seconds = usage?.seconds ?? meter.seconds;
    else if (event?.type === "response.created") meter.pending++;
    else if (/^response\.(?:completed|incomplete|failed)$/.test(event?.type) && event.response?.usage) {
      meter.pending--;
      meter.input_tokens += event.response.usage.input_tokens || 0;
      meter.output_tokens += event.response.usage.output_tokens || 0;
      meter.largest = Math.max(meter.largest, event.response.usage.input_tokens || 0);
    } else return;
    stats.meter = {...meter};
    stats.tokens = meter.input_tokens + meter.output_tokens;
  }
  const trace = window.debugTrace;
  if (trace) {
    trace.record("microphone", (window.mic || dst.stream).getAudioTracks()[0]);
    trace.record("screen", feed);
    pc.onconnectionstatechange = () => trace.event("connection", pc.connectionState);
  }
  pc.ontrack = ({ track }) => {
    if (track.kind === "audio") {
      trace?.record("reply", track);
      const audio = document.createElement("audio");
      audio.srcObject = new MediaStream([track]);
      audio.autoplay = true;
      document.body.appendChild(audio);
    }
  };
  const tiles = params.tiles || [[0, 0, canvas.width, canvas.height]];
  const visible = new Set();
  // A monitor without a picture holds up nothing. It joins with its first frame.
  const missing = new Set(params.missing);
  const joined = tiles.map(() => -Infinity);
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
  const decoded = tiles.map(() => 0);
  stats.monitors = tiles.length;
  const decoders = tiles.map((rect, index) => {
    const decoder = new VideoDecoder({
      output: (frame) => {
        ctx.drawImage(frame, ...rect);
        frame.close();
        decoded[index]++;
        visible.add(index);
        if (missing.delete(index)) {
          stats.missing = [...missing];
          joined[index] = performance.now();
        }
        if (visible.size + missing.size === tiles.length) stats.frames++;
      },
      error: (e) => (stats.error = e.message),
    });
    decoder.configure({ codec: "vp8", optimizeForLatency: true });
    return decoder;
  });
  window.push = (p) =>
    decoders[p.index ?? 0].decode(
      new EncodedVideoChunk({
        type: p.key ? "key" : "delta",
        timestamp: p.ts,
        data: Uint8Array.from(atob(p.v), (x) => x.charCodeAt(0)),
      }),
    );
  const play = async (b) => {
    const source = ac.createBufferSource();
    source.buffer = await ac.decodeAudioData(
      Uint8Array.from(atob(b), (x) => x.charCodeAt(0)).buffer,
    );
    source.connect(dst);
    source.onended = () => {
      if (!stats.end) {
        stats.end = performance.now();
        if (params.second) {
          setTimeout(() => {
            if (closing) return;
            stats.secondStart = performance.now();
            play(params.second);
          }, 20000);
        }
      } else if (stats.secondStart) {
        stats.secondEnd = performance.now();
      }
    };
    source.start();
  };
  let closing = false;
  function cease(reason) {
    if (closing) return;
    closing = true;
    if (reason !== "finished") window.revoke();
    trace?.event("stop", {reason, heard:stats.heard, spoken:stats.spoken});
    trace?.end();
    stats.stopped = reason;
    stats.stopTime = performance.now();
    if (window.mic && !params.local) {
      document.querySelector("#info").textContent = "Gestoppt";
      document.querySelector("#start").disabled = true;
    }
    window.mic?.getTracks().forEach(t => t.stop());
    feed.stop();
    dst.stream.getTracks().forEach(t => t.stop());
  }
  if (window.mic && !params.local) {
    const button = document.querySelector("#start");
    button.textContent = "Stopp · Esc";
    button.disabled = false;
    button.onclick = () => cease("button");
    window.halt = cease;
    window.mic.getAudioTracks()[0].onended = () => cease("microphone");
  }
  if (params.local) {
    if (window.mic) window.mic.getAudioTracks()[0].onended = () => cease("microphone");

  }
  window.finish = (reason = "finished") => {
    cease(reason);
    if (dc.readyState !== "open") return;
    dc.send(JSON.stringify({ type: "session.close" }));
  };
  const post = (type, obj) => dc.send(JSON.stringify({ type, ...obj }));
  const limit = params.baseline ? 1 : (params.batches ?? 6);
  let phrase = "", lastSpeech = -Infinity, hinted = false;
  const optional = new Set();
  let attachImages = true;
  let revision = 0, correction = null, currentJob = null;
  const retired = new Set(), early = new Set();
  // A stop word blocks input at once. It ends the call only when nothing else follows,
  // so "Lass das Fenster offen" pauses and "Lass das" stops.
  let words = "", stops = 0, wordsAt = -Infinity, doubt = null, turn = 0;
  function interrupt(delta) {
    const at = performance.now();
    if (at - wordsAt > 700) { words = ""; stops = 0; turn++; }
    wordsAt = at;
    words += delta;
    const count = speech.stops(speech.plain(words));
    if (count > stops) {
      window.interruptInput(++revision);
      stats.corrections.push({revision, at});
      trace?.event("pause", {revision});
      const job = currentJob;
      doubt ??= (async () => {
        while (!closing && performance.now() - wordsAt <= 600) await new Promise(r => setTimeout(r, 40));
        doubt = null;
        if (speech.judge(speech.plain(words)) === "stop") return cease("voice");
        // "Stop, open the other window" is a new task. The old one may not go on.
        if (job) retired.add(job);
      })();
    }
    stops = Math.max(stops, count);
    const tail = stats.heard.slice(-180).toLowerCase().replace(/[^\p{L}]+/gu, " ").trim();
    if (!params.local || !delta.trim()) return;
    const markers = /(?:^| )(?:nein|no|falsch|nicht mein(?:e|en|em|er)?|not my|äh nicht|nein nicht|stattdessen|wrong (?:one|window|profile))(?= |$)/gu;
    const match = [...tail.matchAll(markers)].at(-1);
    const fresh = delta.toLowerCase().replace(/[^\p{L}]+/gu, " ").trim();
    if (match && match.index + match[0].length > tail.length - fresh.length) {
      revision++;
      if (currentJob) retired.add(currentJob);
      correction = stats.heard.length - Math.min(delta.length, tail.length - match.index - match[0].length);
      window.interruptInput(revision);
      stats.corrections.push({revision, at});
      trace?.event("correction", {revision, job:currentJob});
    }
  }
  function delegated(m) {
    const id = m.delegation?.id || m.delegation_id;
    if (!id || retired.has(id)) return;
    currentJob = id;
    stats.jobs.push({id, at:performance.now(), revision, heard:stats.heard.slice(-80)});
    if (correction === null) return;
    if (renewed()) replanned(id);
    // The transcript runs behind the voice, so this may still be the corrected request.
    else early.add(id);
  }
  function replanned(id) {
    correction = null;
    early.clear();
    trace?.event("replanned", {revision, job:id});
  }
  // Whether the words since the correction name a new step.
  function renewed() {
    if (speech.redirects(stats.heard.slice(correction))) return true;
    // Only the newest utterance counts here. Otherwise the "nicht" of an earlier one would
    // keep every later request out for the rest of the call.
    const replacement = stats.heard.slice(Math.max(correction, stats.heard.length - words.length));
    // Repairs also arrive as modal constructions ("du musst ... öffnen").
    // Never use an infinitive on its own or a negated instruction to release input.
    const positive = !/\b(?:nicht|kein\w*|never|don't|do not)\b/iu.test(replacement);
    const directed = /\bdu\s+(?:sollst|musst|kannst)\b[^.!?]{0,100}\s(?:öffnen|suchen|finden|anzeigen|aufmachen|wechseln)\b/iu.test(replacement);
    // "Nein, das blaue bitte" names the new target without a verb.
    return positive && (directed || speech.clear(speech.plain(replacement).split(" ")) || /(?:^|\s)(?:such(?:e)?|öffne|zeig(?:e)?|mach(?:e)?|starte|kannst du|weiter|open|show|search|resume)\b/iu.test(replacement));
  }
  function hint(delta) {
    const now = performance.now();
    if (now - lastSpeech > 1800) {
      phrase = "";
      hinted = false;
    }
    lastSpeech = now;
    phrase = (phrase + delta).slice(-350);
    if (hinted || /\b(nicht|kein|never|don't|do not)\b/i.test(phrase)) return;
    // A partial request can steer Live. Only delegated tool calls may send input.
    if (!/(?:öffne|starte|open|launch|start)\s+(?:(?:den|das|die|einen?|the|a)\s+)?[\p{L}\d-]{3,}\s|\S+\s+(?:öffnen|starten|aufmachen)(?:\s|$)/iu.test(phrase)) return;
    hinted = true;
    const event_id = crypto.randomUUID();
    optional.add(event_id);
    trace?.event("early.hint", {phrase});
    post("session.thinking.append", {event_id, delegation_id:null,
      content:"If the ongoing speech already clearly requests a reversible opening step, delegate just that step now while listening. Never infer missing targets or repeat work already started."});
  }
  // Compare only the addressed monitor to the last explicit backend frame.
  const thumb = document.createElement("canvas");
  thumb.width = 90;
  thumb.height = 50;
  const pixels = thumb.getContext("2d", {willReadFrequently:true});
  let reference = null;
  function sample(rect) {
    pixels.drawImage(canvas, ...rect, 0, 0, thumb.width, thumb.height);
    return pixels.getImageData(0,0,thumb.width,thumb.height).data;
  }
  function scopeGuard(request) {
    if (request.scope === "system" || !Array.isArray(request.steps)) return null;
    if (request.steps.some(s => typeof s === "string" && /^key (volumeup|volumedown|mute)$/i.test(s)))
      return "System audio keys affect every app. Find the requested window using Activities and inspect the app control. Never broaden scope.";
    return null;
  }
  // The delegated model must have seen the monitor before it chose a target there.
  const begun = new Map();
  function unseenGuard(steps, since) {
    if (!Array.isArray(steps) || !params.missing?.length) return null;
    for (const step of steps) {
      if (typeof step !== "string" || !/^\s*(?:click|double|drag|rightclick|scroll)(?!\p{L})/iu.test(step)) continue;
      // The worker reads more spellings of a number than this check does.
      const match = /^(?:(?:click|double|rightclick)((?: \d+){2})|scroll((?: \d+){2}) -?\d+|drag((?: \d+){4}))$/.exec(step.trim().replace(/\s+/g, " "));
      if (!match) return "Unsupported input or coordinates.";
      const [x, y, x2 = x, y2 = y] = (match[1] || match[2] || match[3]).trim().split(" ").map(Number);
      // It moves a drag in twelve steps, and each of them reaches what lies there.
      for (let i = 0; i <= 12; i++) {
        const px = x + (x2 - x) * i / 12, py = y + (y2 - y) * i / 12;
        const index = tiles.findIndex(([l,t,w,h])=>px>=l && px<l+w && py>=t && py<t+h);
        if (missing.has(index)) return "There is no picture of that monitor yet. Act only on monitors that show one.";
        if (joined[index] > since - 1500) return "There was no picture of that monitor when you chose the target. Look at it now, then decide again.";
      }
    }
    return null;
  }
  function clickGuard(steps, call) {
    if (!Array.isArray(steps)) return null;
    let clicked = false, dismissed = false;
    for (const step of steps) {
      if (typeof step !== "string") continue;
      if (step === "key escape") dismissed = true;
      const match = /^(click|double|drag|rightclick)\s+(\d+)\s+(\d+)/.exec(step);
      if (!match) continue;
      if (clicked || dismissed) return "Inspect the new view before another click. One pointer target per call.";
      clicked = true;
      if (!reference) continue;
      const x=Number(match[2]), y=Number(match[3]);
      const index=tiles.findIndex(([l,t,w,h])=>x>=l && x<l+w && y>=t && y<t+h);
      if (index < 0) continue;
      const a=reference[index], b=sample(tiles[index]);
      let changed=0;
      for(let j=0;j<a.length;j+=4){
        const diff=0.299*(a[j]-b[j])+0.587*(a[j+1]-b[j+1])+0.114*(a[j+2]-b[j+2]);
        if (Math.abs(diff)>45) changed++;
      }
      const ratio=changed/(a.length/4);
      trace?.event("target.check",{call,index,x,y,ratio});
      if (ratio>0.35) return "View changed. Re-evaluate the latest frame and the target before acting.";
    }
    return null;
  }
  function feedback(before, call) {
    if (!attachImages || stats.frames <= before) return;
    // Use the existing shared video, never a new capture surface.
    const max = Math.min(pc.sctp?.maxMessageSize || 65536, 240000);
    for (const q of [0.64, 0.4, 0.22]) {
      const url = canvas.toDataURL("image/jpeg", q);
      if (url.length + 512 > max) continue;
      const event_id = crypto.randomUUID();
      optional.add(event_id);
      post("response.item.create", {event_id,item:{type:"message",role:"user",
        content:[{type:"input_image", image_url:url}]}});
      reference = tiles.map(sample);
      trace?.event("feedback", {call,frame:stats.frames,bytes:url.length});
      return;
    }
    trace?.event("feedback.skip", {call,max});
  }
  dc.onmessage = async (e) => {
    const m = JSON.parse(e.data);
    trace?.incoming(m);
    bill(m);
    if (m.type === "error" && optional.has(m.error?.client_event_id)) {
      attachImages = false;
      trace?.event("optional.error",m.error?.code);
      return;
    }
    if (m.type === "error")
      stats.error = m.error?.message || m.message || m.code;
    if (m.type === "session.closed") {
      if (!closing) cease("provider");
      stats.usage = m.usage || {};
      pc.close();
      return;
    }
    if (closing) return;
    if (m.type === "session.started") {
      stats.ready ??= performance.now();
      if (params.local && params.seconds && !stats.deadline) {
        stats.deadline = performance.now() + params.seconds*1000;
        setTimeout(() => cease("timeout"), params.seconds*1000);
      }
      await tx.sender.replaceTrack(feed);
      feed.requestFrame();
      if (params.audio) setTimeout(() => { stats.start = performance.now(); play(params.audio); }, 550);
      else {
        ac.createMediaStreamSource(window.mic).connect(dst);
        if (!params.local) document.querySelector("#info").textContent = "Live · Mikrofon und VM-Bildschirm aktiv";
      }
    }
    if (m.type === "session.input_transcript.delta") {
      // Two utterances may arrive without a space, which would hide a leading "Nein".
      stats.heard += (stats.heard && performance.now() - wordsAt > 700 ? " " : "") + m.delta;
      interrupt(m.delta);
      if (closing) return;
    }
    if (params.local && m.type === "session.input_transcript.delta") hint(m.delta);
    if (m.type === "session.output_transcript.delta") {
      const before = speech.claims(stats.spoken);
      stats.spoken += m.delta;
      if (speech.claims(stats.spoken) > before)
        stats.claims.push({at:performance.now(), actions:stats.actions, text:stats.spoken.slice(-120)});
      if (params.local && /(?:ich stoppe|ich höre (?:jetzt )?auf|ich nehme jetzt keine weiteren aktionen|i(?:'m| am) stopping)[.,! ]*$/iu.test(stats.spoken.slice(-90))) {
        cease("stop acknowledged");
        return;
      }
    }
    if (m.type === "session.delegation.created") delegated(m);
    if (m.type === "session.delegation.created") hinted = true;
    if (trace && m.type === "session.delegation.created")
      trace.event("transcripts", {heard:stats.heard, spoken:stats.spoken});
    if (m.type === "session.delegation.created")
      stats.delegated ??= performance.now();
    if (m.event?.type === "response.created") begun.set(m.delegation_id, performance.now());
    const i = m.event?.item;
    if (
      m.event?.type === "response.output_item.done" &&
      i?.type === "function_call"
    ) {
      if (seen.has(i.call_id)) return;
      seen.add(i.call_id);
      const received = performance.now();
      stats.requests++;
      if (
        (limit && stats.requests > limit) ||
        i.name !== (params.baseline ? "desktop" : "input")
      ) {
        stats.error = (limit && stats.requests > limit) ? "batch limit" : "unexpected tool";
        return;
      }
      if (params.local && (!stats.frames || !stats.bytes || !stats.heard.trim())) {
        stats.error = "missing speech or screen";
        cease("incomplete media");
        return;
      }
      // Another call can arrive while this one waits, so its arguments stay local.
      let request;
      try { request = stats.request = JSON.parse(i.arguments); }
      catch {
        stats.error = "invalid tool arguments";
        cease("invalid tool arguments");
        return;
      }
      const job = m.delegation_id;
      if (doubt) await doubt;
      if (closing) return;
      const version = revision;
      // A job from the middle of the correction may not know its end. The first call is
      // refused, and what it asks for after that refusal is newer than the correction.
      const again = params.local && correction !== null && early.has(job) && job === currentJob && renewed();
      if (again) replanned(job);
      const stale = params.local && (correction !== null || retired.has(job) ||
        (revision > 0 && (!job || job !== currentJob)));
      trace?.event("request", {call:i.call_id, job, revision, request});
      stats.called = performance.now();
      const before = stats.frames;
      const blocked = stale ? "User corrected the task. End this delegation. Do not retry."
        : again ? "The user just corrected this step. Repeat it only if the newest request asks for it."
        : params.local && (scopeGuard(request) || unseenGuard(request?.steps, begun.get(job) ?? received) || clickGuard(request?.steps, i.call_id));
      const result = blocked ? {state:"blocked",reason:blocked} : await window.execute({...request, epoch:version, turn});
      trace?.event("result", {call:i.call_id, result});
      if (closing) return;
      stats.result = result;
      if (!params.baseline && result.state === "dispatched") {
        const steps = request.steps;
        const waitOnly = steps.every(s => s === "wait" || s.kind === "wait");
        if (waitOnly) stats.waits++;
        else stats.actions++;
      }
      if (params.interrupt && !stats.interruptAt) {
        stats.interruptAt = performance.now();
        await play(params.interrupt);
      }
      stats.done = performance.now();
      if (!params.baseline) {
        stats.history.push({
          request,
          result,
          received,
          at: Number.isFinite(stats.end) ? stats.done - stats.end : null,
        });
        if (params.local) {
          const until = performance.now() + 530;
          do {
            await new Promise(resolve => setTimeout(resolve, 85));
          } while (!closing && performance.now() < until &&
                   (stats.frames === before || performance.now() - stats.done < 245));
        } else await new Promise((resolve) => setTimeout(resolve, 500));
      }
      if (closing) return;
      if (params.baseline && result.announcement) {
        post("session.instructions.append", {
          event_id: crypto.randomUUID(), delegation_id: null,
          content: result.announcement,
        });
        delete result.announcement;
      }
      post("response.item.create", {
        item: {
          type: "function_call_output",
          call_id: i.call_id,
          output: JSON.stringify(version === revision ? result : {state:"cancelled",reason:"User correction. End this task."}),
        },
      });
      if (params.local && !stale && version === revision) {
        try { feedback(blocked ? -1 : before, i.call_id); }
        catch { trace?.event("feedback.skip", {call:i.call_id}); }
      }
      post("response.create", {});
    }
  };
  let lastSignal=performance.now();
  setInterval(async () => {
    if (closing) return;
    if (window.micLevel) {
      stats.micDb = window.micLevel();
      if (stats.micDb > -80) lastSignal=performance.now();
      stats.silent=performance.now()-lastSignal>8000;
    }
    for (const s of (await pc.getStats()).values()) {
      if (s.type === "outbound-rtp" && s.kind === "video")
        stats.bytes = s.bytesSent;
      if (s.type === "outbound-rtp" && s.kind === "audio")
        stats.micBytes = s.bytesSent;
      if (s.type === "inbound-rtp" && s.kind === "audio")
        stats.audio = s.bytesReceived;
    }
    trace?.event("transport", {frames:stats.frames, decoded:[...decoded], micDb:stats.micDb, micBytes:stats.micBytes, videoBytes:stats.bytes, replyBytes:stats.audio});
  }, 500);
  await pc.setLocalDescription(await pc.createOffer());
  if (closing || window.cancelled) return;
  const sdp = await window.offer(pc.localDescription.sdp);
  if (closing) return;
  await pc.setRemoteDescription({ type: "answer", sdp });
}
