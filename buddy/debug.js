() => {
  const recordings = [];
  let queue = Promise.resolve();
  let stopped = false;
  const stamp = () => performance.timeOrigin + performance.now();
  function failure(e) {
    window.stats.error = "Debug recording failed: " + e.message;
    window.revoke();
  }
  function event(kind, data = null) {
    const at = stamp();
    queue = queue.then(() => window.traceEvent(kind, data, at)).catch(failure);
  }
  function record(name, track) {
    if (stopped) return;
    const mimeType = track.kind === "video" ? "video/webm;codecs=vp8" : "audio/webm;codecs=opus";
    const recorder = new MediaRecorder(new MediaStream([track]), {mimeType});
    const done = new Promise(resolve => recorder.onstop = resolve);
    recorder.onerror = e => failure(e.error);
    recorder.ondataavailable = e => {
      if (!e.data.size) return;
      const at = stamp();
      queue = queue.then(async () => {
        const bytes = new Uint8Array(await e.data.arrayBuffer());
        let binary = "";
        for (let i=0; i<bytes.length; i+=32768)
          binary += String.fromCharCode(...bytes.subarray(i,i+32768));
        await window.traceChunk(name,btoa(binary));
        await window.traceEvent("chunk",{name,bytes:bytes.length,timecode:e.timecode},at);
      }).catch(failure);
    };
    recorder.start(500);
    recordings.push({recorder,done});
    event("recording",{name,mimeType});
  }
  function end() {
    stopped = true;
    for (const {recorder} of recordings)
      if (recorder.state !== "inactive") recorder.stop();
  }
  function incoming(m) {
    const inner = m.event || m;
    const item = inner.item;
    const data = {type:m.type, event:inner.type, id:inner.event_id, delegation:m.delegation_id || m.delegation?.id,
      response:inner.response_id || inner.response?.id, status:inner.response?.status,
      usage:inner.response?.usage || m.usage, error:inner.error?.message || m.error?.message};
    if (/transcript|output_text|function_call_arguments/.test(inner.type))
      Object.assign(data,{delta:inner.delta,text:inner.text,transcript:inner.transcript});
    if (item?.type === "function_call")
      Object.assign(data,{name:item.name,call:item.call_id,args:item.arguments});
    event("model",data);
  }
  window.debugTrace = {record, event, incoming, end, async flush() {
    end();
    await Promise.all(recordings.map(r => r.done));
    await queue;
  }};
}
