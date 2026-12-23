"""Optional Linux microphone fallback for a silent browser capture track."""

import asyncio
import base64
import json
import os
import shutil
import subprocess
from contextlib import asynccontextmanager, suppress


def selected_source(query):
    if not shutil.which("parec") or not shutil.which("pactl"):
        return None

    def read(*args):
        return subprocess.check_output(
            ["pactl", *args], text=True, timeout=2, stderr=subprocess.DEVNULL
        ).strip()

    try:
        sources = json.loads(read("-f", "json", "list", "sources"))
        default = read("get-default-source") if not query else None
        candidates = [
            s
            for s in sources
            if not s["name"].endswith(".monitor")
            and (
                query in s["description"].casefold() if query else s["name"] == default
            )
        ]
        if len(candidates) == 1:
            return candidates[0]["name"], candidates[0]["description"]
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        return None
    return None


@asynccontextmanager
async def capture(page, device, stop):
    # The input is pinned to one source. No microphone audio is written to disk.
    await page.evaluate("""async () => {
      window.mic?.getTracks().forEach(t=>t.stop());
      const ctx=window.micContext || new AudioContext();
      window.micContext=ctx;
      await ctx.resume();
      const dst=ctx.createMediaStreamDestination();
      const meter=ctx.createAnalyser();
      meter.fftSize=8192;
      meter.connect(dst);
      const samples=new Float32Array(meter.fftSize);
      window.micLevel=()=>{
        meter.getFloatTimeDomainData(samples);
        let peak=0;
        for(const v of samples) peak=Math.max(peak,Math.abs(v));
        return Math.round(20*Math.log10(Math.max(peak,1e-6)));
      };
      window.mic=dst.stream;
      let next=0;
      window.pcm=encoded=>{
        const raw=Uint8Array.from(atob(encoded),c=>c.charCodeAt(0));
        const values=new Int16Array(raw.buffer);
        const buf=ctx.createBuffer(1,values.length,48000);
        const channel=buf.getChannelData(0);
        for(let i=0;i<values.length;i++) channel[i]=values[i]/32768;
        const node=ctx.createBufferSource();
        node.buffer=buf;
        node.connect(meter);
        if(next<ctx.currentTime) next=ctx.currentTime+0.06;
        if(next>ctx.currentTime+0.25) return;
        node.start(next);
        next+=buf.duration;
      };
    }""")
    proc = await asyncio.create_subprocess_exec(
        "parec",
        "--device=" + device,
        "--raw",
        "--format=s16le",
        "--rate=48000",
        "--channels=1",
        "--latency-msec=40",
        stdout=asyncio.subprocess.PIPE,
        start_new_session=True,
        env={k: v for k, v in os.environ.items() if k != "OPENAI_API_KEY"},
    )

    async def pump():
        try:
            while not stop.is_set():
                block = await proc.stdout.readexactly(3840)
                await page.evaluate(
                    "data=>window.pcm(data)", base64.b64encode(block).decode()
                )
        except asyncio.IncompleteReadError:
            stop.set()
        finally:
            if not stop.is_set():
                stop.set()

    task = asyncio.create_task(pump())
    try:
        yield
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        if proc.returncode is None:
            with suppress(ProcessLookupError):
                proc.terminate()
        await proc.communicate()
