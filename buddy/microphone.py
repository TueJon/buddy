"""Select and check the same browser audio track used for the call."""

import asyncio

from .pulse import capture, selected_source


class MicError(RuntimeError):
    """No usable microphone was selected."""


async def prepare(page, local, stop, trace, stack):
    await page.context.grant_permissions(
        ["microphone"], origin="http://127.0.0.1:48999"
    )
    devices = await page.evaluate("""async () => (await navigator.mediaDevices.enumerateDevices())
      .filter(d=>d.kind==="audioinput" && d.deviceId!=="communications")
      .map(d=>({label:d.label,id:d.deviceId}))""")
    names = [d for d in devices if d["id"] != "default"]
    query = (getattr(local, "mic", None) or "").strip().casefold()
    check = getattr(local, "mic_check", False)
    matches = [d for d in names if query in d["label"].casefold()]
    if check or (query and len(matches) != 1):
        for d in names:
            print("  ·", d["label"], flush=True)
    if query and len(matches) != 1:
        raise MicError(
            "Bitte mit --mic einen eindeutigen Teil des Gerätenamens angeben."
        )
    info = await page.evaluate(
        """async id => {
      const audio={echoCancellation:true};
      if(id) audio.deviceId={exact:id};
      window.mic=await navigator.mediaDevices.getUserMedia({audio});
      const track=window.mic.getAudioTracks()[0];
      const ctx=new AudioContext();
      await ctx.resume();
      const analyser=ctx.createAnalyser();
      analyser.fftSize=4096;
      const source=ctx.createMediaStreamSource(window.mic);
      source.connect(analyser);
      const samples=new Float32Array(analyser.fftSize);
      window.micLevel=()=>{
        analyser.getFloatTimeDomainData(samples);
        let peak=0;
        for(const v of samples) peak=Math.max(peak,Math.abs(v));
        return Math.round(20*Math.log10(Math.max(peak,1e-6)));
      };
      window.micContext=ctx;
      return {label:track.label,rate:track.getSettings().sampleRate};
    }""",
        matches[0]["id"] if query else None,
    )
    print("Mikrofon ·", info["label"], flush=True)
    print(
        "Pegeltest · Bitte kurz sprechen. Auftrag erst nach der Live-Meldung."
        if not check
        else "Pegeltest · Bitte kurz sprechen.",
        flush=True,
    )
    info["backend"] = "browser"
    fallback = None
    peak = -120
    hits = 0
    for i in range(85):
        if i == 25 and hits < 3 and not stop.is_set():
            fallback = await asyncio.to_thread(selected_source, query)
            if fallback:
                if trace:
                    trace.event(
                        "microphone",
                        {**info, "peak_dbfs": peak, "signal_samples": hits},
                    )
                device, label = fallback
                print(
                    f"Chrome liefert zu wenig Signal. Prüfe Linux-Audio direkt · {label}",
                    flush=True,
                )
                await stack.enter_async_context(capture(page, device, stop))
                info = {"backend": "parec", "label": label, "rate": 48000}
                hits = 0
                peak = -120
        if i == 60 and not fallback:
            break
        if stop.is_set():
            return False
        await asyncio.sleep(0.1)
        level = await page.evaluate("micLevel()")
        peak = max(peak, level)
        if level > -80:
            hits += 1
        if check and i % 5 == 4:
            print(f"{level:4} dBFS  " + "▏" * max(0, (level + 80) // 3), flush=True)
        if not check and hits >= 3:
            break
    if trace:
        trace.event("microphone", {**info, "peak_dbfs": peak, "signal_samples": hits})
    if hits < 3:
        if fallback:
            raise MicError(
                f"Auch Linux liefert kein Signal von {info['label']}. Kein Live-Anruf. Prüfe Hardware und USB oder teste mit --mic-check --mic NAME ein anderes Mikrofon."
            )
        raise MicError(
            "Kein verwertbares Mikrofonsignal. Kein Live-Anruf gestartet. Prüfe --mic-check oder wähle --mic NAME."
        )
    print(f"Mikrofonsignal erkannt · Spitze {peak} dBFS", flush=True)
    return True
