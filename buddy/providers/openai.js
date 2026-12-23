// GPT-Live speaks. A delegated Responses model acts on sampled frames.
(config, media, emit) => {
  const pc = new RTCPeerConnection();
  const channel = pc.createDataChannel("oai-events");
  const responses = new Map(), optional = new Set();
  let images = true;
  const post = (type, fields) => {
    if (channel.readyState === "open") channel.send(JSON.stringify({type, ...fields}));
  };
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
    emit("usage", {total:meter.input_tokens + meter.output_tokens, meter:{...meter}});
  }
  channel.onmessage = ({data}) => {
    const m = JSON.parse(data), event = m.event, job = m.delegation?.id || m.delegation_id;
    bill(m);
    if (m.type === "error") {
      const extra = optional.has(m.error?.client_event_id);
      if (extra) images = false;
      emit("error", {message:m.error?.message || m.message || m.code, fatal:!extra});
    } else if (m.type === "session.started") emit("ready");
    else if (m.type === "session.closed") { emit("closed", {usage:m.usage}); pc.close(); }
    else if (m.type === "session.input_transcript.delta") emit("heard", {text:m.delta});
    else if (m.type === "session.output_transcript.delta") emit("speech", {text:m.delta});
    else if (m.type === "session.delegation.created") {
      responses.set(job, job);
      emit("begin", {response:job});
    } else if (event?.type === "response.created") {
      responses.set(job, event.response.id);
      emit("begin", {response:event.response.id, parent:job});
    } else if (event?.type === "response.output_item.done" && event.item?.type === "function_call") {
      const {call_id:id, name, arguments:raw} = event.item;
      let args = null;
      try { args = JSON.parse(raw); } catch { /* The host refuses it with a reason. */ }
      emit("call", {id, name, args, response:event.response_id || responses.get(job)});
    }
  };
  return {
    boundaries:true, grid:null, pace:null, images:true,
    async open() {
      pc.addTrack(media.audio, new MediaStream([media.audio]));
      pc.addTransceiver(media.video, {direction:"sendonly"});
      pc.ontrack = ({track}) => track.kind === "audio" && media.play(track);
      await pc.setLocalDescription(await pc.createOffer());
      await pc.setRemoteDescription({type:"answer", sdp:await media.offer(pc.localDescription.sdp)});
    },
    result(call, payload, snapshot) {
      post("response.item.create", {item:{type:"function_call_output", call_id:call.id, output:JSON.stringify(payload)}});
      const url = images && snapshot?.(Math.min(pc.sctp?.maxMessageSize || 65536, 240000));
      if (url) {
        const event_id = crypto.randomUUID();
        optional.add(event_id);
        post("response.item.create", {event_id, item:{type:"message", role:"user", content:[{type:"input_image", image_url:url}]}});
      }
      post("response.create", {});
    },
    close() { post("session.close", {}); },
    async stats() { return pc.connectionState === "closed" ? [] : (await pc.getStats()).values(); },
  };
}
