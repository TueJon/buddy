// GPT-Live speaks. The host plans itself on the growing transcript, so the first clear
// step runs while the user is still talking and every later one knows the newest words.
(config, media, emit) => {
  const now = () => performance.now();
  // Without a voice there is no speaking model, only streaming recognition, and answers
  // appear as text. The screen then goes to the planner alone.
  const silent = config.voice === false;
  const pc = silent ? null : new RTCPeerConnection();
  const channel = pc?.createDataChannel("oai-events");
  let socket = null, streamed = 0;
  const post = (type, fields) => {
    if (channel?.readyState === "open") channel.send(JSON.stringify({type, event_id:crypto.randomUUID(), ...fields}));
  };
  // Speech and input in the order they happened. An input splits the utterance around it.
  const story = [];
  const PAUSE = config.pause ?? 700, GAP = config.gap ?? 450, CHAIN = config.chain ?? 12;
  const HUSH = config.hush ?? 350, LANES = config.lanes ?? 2, OUTAGE = config.outage ?? 20000;
  let serial = 0, version = 0, planned = 0, spokeAt = -Infinity, startedAt = -Infinity;
  let rested = true, chain = 0, delegation = null, closed = false;
  // What Buddy typed since the caret was last placed. Null when an interruption left it unclear.
  let draft = "";
  // How often the same input was sent since the last new words.
  const sent = new Map();
  const signature = steps => steps.join(";").replace(/\d+(?:\.\d+)?/gu, n => Math.round(n / 20));
  const meter = {seconds:null, input_tokens:0, cached_tokens:0, output_tokens:0, plans:0};
  const bill = () => emit("usage", {total:meter.input_tokens + meter.output_tokens, meter:{...meter}});
  function note(kind, text) {
    const last = story.at(-1);
    if (last?.kind === kind && (kind === "user" || kind === "voice")) last.text += text;
    else story.push({kind, text});
    while (story.length > (config.memory ?? 60)) story.shift();
  }
  // Filler and punctuation tell the planner nothing new.
  const EMPTY = /^(?:ä+h*m*|öh+m*|h*m+h*m*|uh+m*)?$/u;
  function heard(text) {
    if (now() - spokeAt > PAUSE && story.at(-1)?.kind === "user") text = " " + text;
    media.trace?.event("heard", {text});
    note("user", text);
    words += text;
    spokeAt = now();
    rested = false;
    if (EMPTY.test(plainly(text))) return;
    version++;
    chain = 0;
    sent.clear();
  }
  // Typed text is limited per step and to characters the keyboard has.
  function split(steps) {
    return steps.flatMap(step => {
      if (!step.startsWith("type ")) return [step];
      const text = step.slice(5).replace(/[„“”«»]/gu, '"').replace(/[‚‘’]/gu, "'").replace(/[–—]/gu, "-").replace(/…/gu, "...").replace(/\s/gu, " ");
      return (text.match(/.{1,100}/gu) || []).map(part => "type " + part);
    });
  }
  // "rewrite TEXT" states what the own text should be. The host works out the difference,
  // because a select-all does nothing in a terminal and counted backspaces go wrong.
  function resolve(steps) {
    let text = draft;
    return steps.flatMap(step => {
      if (/^rewrite(?: |$)/u.test(step)) {
        if (text === null) return ["unclear"];
        const wanted = split(["type " + step.slice(8)]).map(s => s.slice(5)).join("");
        let same = 0;
        while (same < text.length && text[same] === wanted[same]) same++;
        const out = text.length > same ? ["erase " + (text.length - same)] : [];
        if (wanted.length > same) out.push(...split(["type " + wanted.slice(same)]));
        text = wanted;
        return out;
      }
      text = follow(text, step);
      return split([step]);
    });
  }
  // Enter submits. Where text was typed, it needs the user's word for it, unless the text
  // went into the launcher, an address bar or a search.
  let words = "", place = "";
  const SUBMIT = /(?:^| )(?:enter|return|eingabetaste|submit|confirm|search|such\p{L}*|(?:ab)?(?:ge)?schick\p{L}*|abzuschicken|(?:ab)?send\p{L}*|bestätig\p{L}*)(?= |$)/u;
  const SENDS = /^key (?:(?:ctrl|control|strg|alt|super|win|meta)\+)*(?:enter|return)$/iu;
  // Pressing Delete always counts as deleting, whatever the model calls it.
  const DELETES = /^key (?:\w+\+)*(?:delete|del|entf)$/iu;
  function submits(steps) {
    let text = draft, spot = place;
    for (const step of steps) {
      if (SENDS.test(step) && text !== "" && !/^key (?:super|ctrl\+[lft])$/u.test(spot)) return !SUBMIT.test(plainly(words));
      if (follow(text, step) === "") spot = step;
      text = follow(text, step);
    }
    return false;
  }
  function follow(text, step) {
    if (step.startsWith("type ")) return text === null ? null : text + step.slice(5);
    if (step.startsWith("erase ")) return text && text.slice(0, -Number(step.slice(6)));
    if (step === "wait" || step.startsWith("scroll ")) return text;
    if (/^key shift\+(?:enter|return)$/iu.test(step)) return text === null ? null : text + "\n";
    if (/^key (?:print|druck|printscreen|f\d+|playpause|nexttrack|previoustrack|volume\w+|mute)$/iu.test(step)) return text;
    if (step === "key space") return text === null ? null : text + " ";
    if (step === "key backspace") return text && text.slice(0, -1);
    return "";
  }
  function refuse(steps, reason) {
    note("input", steps.join("; ") + " -> refused: " + reason);
    if (++chain < CHAIN) again = true;
  }
  // While the user speaks, a second plan starts before the first one is back. Usually the
  // first only says "nothing yet". Once one of them acts, the others are out of date.
  let flying = 0, acting = false, turn = 0, newest = 0, again = false, goodAt = now();
  // A question to the user, open until new words answer it.
  let asked = null;
  async function plan() {
    if (closed || acting || flying >= LANES) return;
    const speaking = now() - spokeAt <= PAUSE || now() < open, seen = version, from = turn, at = now(), number = ++serial;
    flying++;
    again = false;
    planned = version;
    startedAt = at;
    if (!speaking) rested = true;
    const response = "plan" + number;
    emit("begin", {response, picture:true});
    let answer;
    try {
      answer = await media.plan({id:response, story:story.map(({kind, text}) => [kind, text]), speaking, draft, image:config.sharp ? null : media.snapshot(400000)});
    } catch (e) {
      flying--;
      planned = -1;
      // A short outage must not end the call.
      startedAt = now() + 500;
      return emit("error", {message:"planner: " + String(e.message || e).slice(0, 120), fatal:now() - goodAt > OUTAGE});
    }
    flying--;
    goodAt = now();
    const stale = from !== turn || acting || number < newest;
    media.trace?.event("plan", {response, ms:Math.round(now() - at), speaking, stale, behind:version - seen, heard:story.findLast(s => s.kind === "user")?.text.slice(-80), seen:answer.seen, aim:answer.aim, steps:answer.steps, effect:answer.effect, say:answer.say});
    meter.plans++;
    for (const key of ["input_tokens", "cached_tokens", "output_tokens"]) meter[key] += answer[key] || 0;
    bill();
    if (closed || stale) return;
    newest = number;
    // The steps did not fit the pictures of the monitors.
    if (answer.refused) return refuse(answer.steps, answer.refused);
    // Words that arrived meanwhile can answer or change what would be said or sent.
    const current = version === seen;
    if (answer.say && !answer.steps?.length) {
      if (current && !speaking && answered !== version && !(asked && asked.version === version) && told !== answer.say) { answered = version; speak(answer.say, seen); }
      return;
    }
    if (!answer.steps?.length) return;
    // Models also name a key without the word key. The rules below must see it as one.
    answer.steps = answer.steps.map(s => /^\s*(?!(?:wait|rewrite)\s*$)\S+\s*$/u.test(s) ? "key " + s.trim() : s);
    if (answer.steps.some(s => DELETES.test(s))) answer.effect = "deletes";
    if (answer.effect === "reaches_people" || answer.effect === "deletes") {
      if (!current) { again = true; return; }
      // Sending and deleting need an answer to a question that named what is at stake.
      // A yes to one of them never covers the other.
      const lock = answer.effect;
      if (!(asked?.lock === lock && version > asked.version && answer.confirmed)) {
        if (!(asked?.lock === lock && asked.version === version)) {
          speak(answer.say || QUESTION[config.language === "en" ? "en" : "de"][lock], seen, lock);
          note("input", answer.steps.join("; ") + " -> held back until the user confirms");
        }
        return;
      }
    }
    const steps = resolve(answer.steps), key = signature(steps);
    if (!steps.length) return;
    if (steps.includes("unclear"))
      return refuse(answer.steps, "An interruption left the typed text unclear. Read it on the screen. In a terminal, key ctrl+u clears the line.");
    if (submits(steps))
      return refuse(steps, "Enter was not requested. The text stays in the field. Tell the user that it is ready.");
    if ((sent.get(key) || 0) >= 2)
      return refuse(steps, "Sent twice already without success. Try another way or ask the user.");
    sent.set(key, (sent.get(key) || 0) + 1);
    if (answer.seen) note("view", answer.seen);
    asked = null;
    chain++;
    turn++;
    acting = true;
    emit("call", {id:response, name:"input", args:{steps, scope:answer.scope, aim:answer.aim}, response, stamps:answer.stamps});
  }
  const QUESTION = {
    de: {reaches_people:"Soll ich das so abschicken?", deletes:"Soll ich das wirklich löschen?"},
    en: {reaches_people:"Shall I send it like this?", deletes:"Shall I really delete this?"},
  };
  let told = "", answered = -1;
  function speak(text, seen, lock = null) {
    told = text;
    if (lock || text.trim().endsWith("?")) asked = {version:seen, lock};
    note("told", text);
    silent ? media.tell(text) : report(text);
  }
  function report(text) {
    post("session.commentary.append", {delegation_id:delegation, content:text});
  }
  // A second model listens to the sound itself. It corrects misheard words and notices when
  // the user takes something back. The fast planner never waits for it.
  const listener = config.ear !== false && media.hear ? media.ear(silent ? 24000 : 16000) : null;
  const sound = listener || (silent ? media.ear(24000) : null);
  let caught = "", from = null, lastLoud = -Infinity, done = -Infinity, open = -Infinity;
  const plainly = s => s.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, " ").trim();
  function listen() {
    for (const b of listener.blocks) {
      if (b.at <= done || !b.loud) continue;
      from ??= b.at;
      lastLoud = Math.max(lastLoud, b.at);
    }
    if (from === null || now() - lastLoud < HUSH && now() - from < 9000) return;
    const begin = from - 400, end = lastLoud, long = end - from >= 200;
    done = now();
    from = null;
    if (long) hear(begin, end);
  }
  async function hear(begin, end) {
    const sentAt = now(), before = caught;
    let ear;
    try { ear = await media.hear({audio:listener.wav(begin), before}); }
    catch (e) { return media.trace?.event("ear.error", String(e.message || e).slice(0, 120)); }
    if (closed) return;
    for (const key of ["input_tokens", "output_tokens"]) meter["ear_" + key] = (meter["ear_" + key] || 0) + ear[key];
    if (ear.heard) caught = ear.heard;
    const heard = plainly(ear.heard), written = plainly(story.filter(s => s.kind === "user").map(s => s.text).join(" ").slice(-400));
    const same = !heard || written.includes(heard), back = ear.intent === "stop" || ear.intent === "correct";
    // The transcript may have caught it already. A second halt would hit the new request.
    const missed = back && !same && media.corrected() < begin && startedAt - end < 2500;
    media.trace?.event("ear", {ms:Math.round(now() - sentAt), after:Math.round(now() - end), heard:ear.heard, intent:ear.intent, same, missed});
    if (ear.intent === "unfinished") open = now() + 2500;
    if (same) return;
    words += " " + ear.heard;
    note("ear", ear.heard + (back ? ` (${ear.intent})` : ""));
    if (missed) { turn++; emit("halt", {heard:ear.heard}); }
    version++;
  }
  const timer = setInterval(() => {
    if (listener && !closed) listen();
    if (closed || acting || !version) return;
    const fresh = version !== planned && now() - startedAt >= GAP;
    // A pause can complete a clause that was still open in the last plan.
    const pause = !rested && now() - spokeAt > PAUSE;
    const retry = again && !flying;
    if (fresh || pause || retry) plan();
  }, 40);
  // Every block goes to the recognizer. A pause ends the turn, which finalizes its words.
  let passed = -Infinity, talking = false, quiet = 0;
  function pump() {
    for (const b of sound.blocks) {
      if (b.at <= passed) continue;
      passed = b.at;
      const bytes = new Uint8Array(Int16Array.from(b.samples, v => Math.max(-1, Math.min(1, v)) * 32767).buffer);
      streamed += bytes.length;
      socket.send(JSON.stringify({type:"input_audio_buffer.append", audio:btoa(String.fromCharCode(...bytes))}));
      if (b.loud) { talking = true; quiet = 0; }
      else if (talking && ++quiet === 6) { talking = false; socket.send('{"type":"input_audio_buffer.commit"}'); }
    }
  }
  // A lost connection is opened again. The sound of the gap is still there and follows.
  let lost = 0;
  const connect = () => recognize().catch(e => {
    if (closed) return;
    if (++lost > 5) return emit("error", {message:String(e.message || e).slice(0, 120)});
    setTimeout(connect, 300 * lost);
  });
  async function recognize() {
    socket = new WebSocket("wss://api.openai.com/v1/realtime?intent=transcription",
      ["realtime", "openai-insecure-api-key." + await media.offer("")]);
    let item = null, stream = null;
    socket.onmessage = ({data}) => {
      const m = JSON.parse(data);
      if (m.type === "session.created" || m.type === "session.updated") {
        emit("ready");
        lost = 0;
        if (passed === -Infinity) passed = now() - 150;
        stream ??= setInterval(() => socket.readyState === 1 && pump(), 50);
      } else if (m.type === "conversation.item.input_audio_transcription.delta" && m.delta) {
        const text = (item && item !== m.item_id ? " " : "") + m.delta;
        item = m.item_id;
        heard(text);
        emit("heard", {text});
      } else if (m.type === "error") emit("error", {message:m.error?.message || m.error?.code});
    };
    socket.onclose = ({code, reason}) => {
      clearInterval(stream);
if (!closed && ++lost <= 5) {
        media.trace?.event("reconnect", {code, reason, lost});
        return setTimeout(connect, 200 * lost);
      }
      if (!closed) emit("error", {message:`speech recognition closed ${code} ${reason}`.trim()});
      emit("closed", {usage:{seconds:Math.round(streamed / 48000)}});
    };
  }
  if (channel) channel.onmessage = ({data}) => {
    const m = JSON.parse(data);
    if (m.type === "error") emit("error", {message:m.error?.message || m.message || m.code});
    else if (m.type === "session.started") emit("ready");
    else if (m.type === "session.closed") { emit("closed", {usage:m.usage}); pc.close(); }
    else if (m.type === "session.input_transcript.delta") { heard(m.delta); emit("heard", {text:m.delta}); }
    else if (m.type === "session.output_transcript.delta") { note("voice", m.delta); emit("speech", {text:m.delta}); }
    else if (m.type === "session.delegation.created") delegation = m.delegation?.id || null;
    else if (m.type === "session.usage.updated") { meter.seconds = m.usage?.seconds ?? meter.seconds; bill(); }
  };
  return {
    boundaries:true, grid:null, pace:null, images:true, still:250,
    async open() {
      if (silent) return connect();
      pc.addTrack(media.audio, new MediaStream([media.audio]));
      pc.addTransceiver(media.video, {direction:"sendonly"});
      pc.ontrack = ({track}) => track.kind === "audio" && media.play(track);
      await pc.setLocalDescription(await pc.createOffer());
      await pc.setRemoteDescription({type:"answer", sdp:await media.offer(pc.localDescription.sdp)});
    },
    say(text) {
      const last = story.at(-1);
      if (last?.kind === "user" && !last.text.endsWith(" ")) text = " " + text;
      heard(text);
      emit("heard", {text});
    },
    result(call, payload) {
      if (payload.state === "sent" && !payload.repeated) for (const step of call.args.steps) {
        if (follow(draft, step) === "") place = step;
        draft = follow(draft, step);
        if (step === "key enter") words = "";
      }
      else if (call.args.steps.some(s => /^(?:type|erase) /u.test(s)) && payload.state === "cancelled") draft = null;
      note("input", call.args.steps.join("; ") + (call.args.aim ? " (" + call.args.aim + ")" : "") + " -> " + payload.state + (payload.reason ? " (" + payload.reason + ")" : ""));
      acting = false;
      // The voice only knows what it is told. This is context, it is not spoken.
      if (call.args.aim) post("session.thinking.append", {delegation_id:null, content:`Input ${payload.state}: ${call.args.aim}`});
      // The next step of a longer task does not need new words.
      if (chain < CHAIN) plan();
    },
    close() { closed = true; clearInterval(timer); silent ? socket?.close() : post("session.close", {}); },
    async stats() { return silent ? [{type:"outbound-rtp", kind:"video", bytesSent:streamed}] : pc.connectionState === "closed" ? [] : (await pc.getStats()).values(); },
  };
}
