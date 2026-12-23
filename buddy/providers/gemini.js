// Gemini Live Interactions: one live model receives the speech and video tracks.
// Serves gemini-live-duplex-1 and gemini-live-1.
(config, media, emit) => {
  const pc = new RTCPeerConnection();
  // Gemini opens a second "events" channel and sends everything on that one.
  const channels = new Set();
  const post = (event_type, fields) => {
    const open = [...channels].filter(c => c.readyState === "open");
    (open.find(c => c === info.spoke) || open[0])?.send(JSON.stringify({event_type, ...fields}));
  };
  // Names and states only, so a failed connection can be explained afterwards.
  const info = {opened:[], events:{}, log:[], get connection() { return pc.connectionState; }, get ice() { return pc.iceConnectionState; }};
  Object.defineProperty(info, "spoke", {value:null, writable:true});
  const drafts = new Map(), turns = {};
  const picture = url => ({type:"image", mime_type:"image/jpeg", data:url.split(",")[1]});
  async function receive(channel, data) {
    // The Live API also delivers JSON in binary frames.
    const m = JSON.parse(typeof data === "string" ? data : await new Response(data).text());
    const id = m.transcript_id;
    info.spoke = channel;
    info.events[m.event_type] = (info.events[m.event_type] || 0) + 1;
    // Raw messages only for trials with synthetic voice and screens.
    if (config.log && !m.event_type.startsWith("output.") && info.log.length < 80)
      info.log.push([Math.round(performance.now()), JSON.stringify(m).slice(0, 600)]);
    switch (m.event_type) {
      case "output.transcript.start": drafts.set(id, m.source); break;
      case "output.transcript.delta": {
        const source = m.source || drafts.get(id);
        if (source === "user") {
          // Interim text is a revisable draft of the same utterance.
          const draft = drafts.get("text" + id) || "";
          const text = draft + m.text;
          if (m.transcription_type !== "interim") drafts.set("text" + id, text);
          emit("heard", {id, text, replace:true});
        } else if (m.transcription_type !== "interim") emit("speech", {text:m.text});
        break;
      }
      case "function_call": {
        let args = m.arguments;
        if (typeof args === "string") try { args = JSON.parse(args); } catch { args = null; }
        emit("call", {id:m.call_id, name:m.name, args});
        break;
      }
      case "interaction.status_update":
        if (m.usage) emit("usage", {total:m.usage.total_tokens, meter:m.usage});
        if (m.status === "idle") emit("idle");
        if (["failed", "cancelled"].includes(m.status)) emit("error", {message:"interaction " + m.status});
        break;
      case "usage_update":
        // Token-billed models report every turn on its own.
        for (const [k, v] of Object.entries(m.usage || {})) if (typeof v === "number") turns[k] = (turns[k] || 0) + v;
        emit("usage", {total:turns.total_tokens, meter:{...turns}});
        break;
      case "interaction.requires_reconnection": emit("error", {message:"reconnection required"}); break;
      case "interaction.completed":
      case "interaction.cancelled": emit("closed", {usage:m.usage || m.interaction?.usage || (Object.keys(turns).length ? {...turns} : undefined)}); pc.close(); break;
      case "error": emit("error", {message:m.error?.message || "provider error"}); break;
    }
  }
  function show(image, mode = "silent", text = "[screen] Now.") {
    const url = image(60000);
    if (url) post("input", {mode, content:[{type:"text", text}, picture(url)]});
  }
  function attach(channel, origin) {
    if (channel.label !== "events") return;
    channels.add(channel);
    channel.onmessage = ({data}) => receive(channel, data);
    // Like the official client, take an open channel as ready.
    const opened = () => { info.opened.push(origin); emit("ready"); };
    if (channel.readyState === "open") opened(); else channel.onopen = opened;
  }
  attach(pc.createDataChannel("events"), "client");
  pc.ondatachannel = ({channel}) => attach(channel, "server");
  pc.onconnectionstatechange = () => pc.connectionState === "failed" && emit("error", {message:"connection failed"});
  return {
    // Neither model announces response starts and Duplex omits barge-in events.
    info, boundaries:false, grid:1000, pace:config.pace || 1050, images:false,
    async open() {
      pc.addTrack(media.audio, new MediaStream([media.audio]));
      // There is no renegotiation, so video has to be part of the first offer.
      pc.addTransceiver(media.video, {direction:"sendonly"});
      pc.ontrack = ({track}) => track.kind === "audio" && media.play(track);
      await pc.setLocalDescription(await pc.createOffer());
      await pc.setRemoteDescription({type:"answer", sdp:await media.offer(pc.localDescription.sdp)});
    },
    result(call, payload, image) {
      post("function_result", {call_id:call.id, name:call.name, is_error:payload.state === "blocked", result:payload});
      // An image inside a function result is read as 33,000 tokens of base64 text. A silent
      // or queued one waits until the model stops calling. Only an immediate one arrives.
      if (image) show(image, "immediate", "[screen] The screen now.");
    },
    show: config.turns ? show : undefined,
    // Only Live 1 takes turns, so only there the host may start one.
    look: config.turns ? image => {
      const url = image?.(60000);
      post("input", {content:[
        {type:"text", text:"[screen] The screen changed."},
        ...(url ? [picture(url)] : []),
      ]});
    } : undefined,
    close() { post("interaction.complete", {}); },
    async stats() { return pc.connectionState === "closed" ? [] : (await pc.getStats()).values(); },
  };
}
