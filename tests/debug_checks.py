"""Offline local WebRTC plumbing with synthetic audio and an inert desktop."""

import asyncio
import base64
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from playwright.async_api import BrowserType, async_playwright

from buddy.debug import Trace
from buddy.rtc import run


class DebugChecks(unittest.IsolatedAsyncioTestCase):
    async def test_debug(self):
        await self.exercise("normal")

    async def test_spoken_stop_during_batch(self):
        await self.exercise("stop")

    async def test_retired_job_after_correction(self):
        await self.exercise("correction")

    async def test_new_task_after_stop_word(self):
        await self.exercise("redirect")

    async def test_request_after_negated_correction(self):
        await self.exercise("negated")

    async def test_contrast_names_the_wrong_and_the_right_target(self):
        await self.exercise("contrast")

    async def test_transcript_ends_after_the_delegation(self):
        await self.exercise("early")

    async def test_window_repair_and_media_scope(self):
        await self.exercise("overview")

    async def test_changed_scene_blocks_click(self):
        await self.exercise("scene")

    async def exercise(self, scenario):
        stop = asyncio.Event()
        launch = BrowserType.launch

        async def fake(browser, **kwargs):
            kwargs["args"].extend(
                ["--mute-audio", "--use-fake-device-for-media-stream"]
            )
            return await launch(browser, **kwargs)

        with tempfile.TemporaryDirectory() as root:
            trace = Trace(Path(root))
            attach = trace.attach

            async def setup(page):
                await attach(page)
                await page.evaluate(
                    """scenario => {
                  if(scenario==="scene"){
                    const draw=CanvasRenderingContext2D.prototype.drawImage;
                    CanvasRenderingContext2D.prototype.drawImage=function(...args){
                      if(this.canvas.width===1440 && window.changed){
                        this.fillStyle="black";
                        this.fillRect(0,0,this.canvas.width,this.canvas.height);
                      }else draw.apply(this,args);
                    };
                  }
                  window.RTCPeerConnection = class {
                    addTrack() {}
                    createOffer(){return {}}
                    addTransceiver(){return {sender:{replaceTrack(){}}}}
                    createDataChannel(){return this.dc={readyState:"open",send:raw=>{
                      const msg=JSON.parse(raw);
                      if(msg.type==="session.thinking.append") window.stats.hinted=true;
                      if(msg.item?.content?.[0]?.type==="input_image") window.stats.updated=true;
                      if(msg.type==="session.close") this.emit({type:"session.closed",usage:{seconds:2}});
                    }}}
                    emit(m){return this.dc.onmessage({data:JSON.stringify(m)})}
                    async getStats(){return [{type:"outbound-rtp",kind:"video",bytesSent:42}]}
                    async setLocalDescription(){this.localDescription={sdp:"private-sdp"}}
                    close(){}
                    async setRemoteDescription(){
                      this.ontrack({track:window.mic.getAudioTracks()[0]});
                      await this.emit({type:"session.started",secret:"private-token"});
                      await this.emit({type:"session.input_transcript.delta",delta:"Kannst du einen Browser öffnen"});
                      const say=delta=>this.emit({type:"session.input_transcript.delta",delta});
                      const job=id=>this.emit({type:"session.delegation.created",delegation:{id}});
                      const call=(id,call_id,steps,scope="application")=>this.emit({type:"response.event",delegation_id:id,event:{
                        type:"response.output_item.done",item:{type:"function_call",call_id,
                        name:"input",arguments:JSON.stringify({steps,scope})}}});
                      setTimeout(async ()=>{
                        await job("first");
                        if(scenario==="normal") return call("first","abc",["click 900 450"]);
                        if(scenario==="overview"){
                          await call("first","wrong",["key volumedown"]);
                          await say(" Nein, du musst das Fenster nicht öffnen.");
                          await job("negative");
                          await call("negative","denied",["key super"]);
                          await say(" Nein, das sollst du machen. Der Player ist offen, du musst es halt irgendwie");
                          await say(" öffnen");
                          await job("fresh");
                          await call("first","old",["key super"]);
                          return call("fresh","open",["key super"]);
                        }
                        if(scenario==="scene"){
                          await call("first","abc",["click 900 450"]);
                          window.changed=true;
                          await new Promise(resolve=>setTimeout(resolve,350));
                          return call("first","miss",["click 150 150"]);
                        }
                        if(scenario==="stop"){
                          call("first","active",["wait","click 150 150"]);
                          await new Promise(resolve=>setTimeout(resolve,100));
                          await say(" hör");
                          await say(" auf");
                          return call("first","late",["click 200 200"]);
                        }
                        const pause=ms=>new Promise(resolve=>setTimeout(resolve,ms));
                        if(scenario==="redirect"){
                          await say(" Stopp,");
                          call("first","old",["click 150 150"]);
                          call("first","old2",["key super"]);
                          await say(" öffne das andere Fenster");
                          await job("second");
                          await pause(900);
                          await call("first","old3",["key escape"]);
                          return call("second","new",["click 900 450"]);
                        }
                        if(scenario==="contrast"){
                          await say(" No, not pink");
                          await say(" —click the light-blue one");
                          await pause(800);
                          await say(" instead.");
                          await job("fresh");
                          await call("first","denied",["key super"]);
                          return call("fresh","new",["click 900 450"]);
                        }
                        if(scenario==="early"){
                          await say(" No, not pink");
                          await job("fresh");
                          await say(" — click the light-blue one instead.");
                          await call("fresh","denied",["key super"]);
                          return call("fresh","new",["click 900 450"]);
                        }
                        if(scenario==="negated"){
                          await say(" Nein, nicht dieses Fenster.");
                          await job("negative");
                          await call("negative","denied",["key super"]);
                          await pause(900);
                          await say("Öffne das andere Fenster");
                          await job("fresh");
                          return call("fresh","new",["click 900 450"]);
                        }
                        call("first","active",["wait","click 150 150"]);
                        await new Promise(resolve=>setTimeout(resolve,100));
                        await say(" Äh, nicht");
                        await say(" das.");
                        await job("obsolete");
                        await say(" Such einfach nach dem Wetter");
                        await job("new");
                        await call("first","late",["click 200 200"]);
                        await call("obsolete","late2",["click 300 300"]);
                        await call("new","abc",["click 900 450"]);
                      },1300);
                    }
                  }
                }""",
                    scenario,
                )

            trace.attach = setup

            def observe(stats):
                if scenario == "scene" and len(stats.get("history", [])) < 2:
                    return
                if stats.get("updated") and stats.get("actions"):
                    stop.set()

            with (
                patch.object(BrowserType, "launch", fake),
                patch("buddy.rtc.offer", return_value="fake"),
            ):
                stats = await run(
                    ["/usr/bin/python3", "-m", "tests.local_synthetic", "--share", "3"],
                    None,
                    compact=True,
                    local=SimpleNamespace(seconds=6, batches=0, trace=trace),
                    stop=stop,
                    observe=observe,
                )
            events = [
                json.loads(line)
                for line in (trace.path / "events.jsonl").read_text().splitlines()
            ]
            inputs = [e for e in events if e["kind"] == "input"]
            if scenario == "stop":
                self.assertEqual(stats["stopped"], "voice")
                # Input pauses at the stop word; the call ends once nothing else follows.
                # A call arriving in between is received, held and never dispatched.
                self.assertNotIn(
                    "dispatched", [x["result"]["state"] for x in stats["history"]]
                )
                self.assertEqual(inputs, [])
                return
            if scenario in ("redirect", "negated", "contrast", "early"):
                late = 3 if scenario == "redirect" else 1
                history = stats["history"]
                self.assertEqual(
                    [x["result"]["state"] for x in history],
                    ["blocked"] * late + ["dispatched"],
                )
                # Calls waiting at the same time keep their own arguments.
                self.assertEqual(
                    [x["request"]["steps"] for x in history],
                    [["click 150 150"], ["key super"], ["key escape"]][-late:]
                    * (late == 3)
                    + [["key super"]] * (late == 1)
                    + [["click 900 450"]],
                )
                self.assertEqual(len(inputs), 3)
                return
            if scenario == "overview":
                history = stats["history"]
                self.assertIn("System audio", history[0]["result"]["reason"])
                self.assertEqual(
                    [x["result"]["state"] for x in history],
                    ["blocked"] * 3 + ["dispatched"],
                )
                self.assertEqual(
                    [x["data"]["args"][-2:] for x in inputs], [[125, 1], [125, 0]]
                )
                return
            if scenario == "scene":
                self.assertIn("View changed", stats["history"][-1]["result"]["reason"])
                self.assertEqual(len(inputs), 3)
            if scenario == "correction":
                self.assertEqual(
                    [x["result"]["state"] for x in stats["history"]],
                    ["blocked", "blocked", "blocked", "dispatched"],
                )
                self.assertEqual(len(inputs), 3)
            self.assertEqual(stats["actions"], 1, stats)
            self.assertTrue(stats.get("hinted"))
            self.assertTrue(stats.get("updated"))
            self.assertEqual(stats["stopped"], "stop")
            raw = (trace.path / "events.jsonl").read_text()
            self.assertNotIn("private-", raw)
            timeline = (trace.path / "timeline.txt").read_text()
            self.assertIn("click 900 450", timeline)
            self.assertIn("dispatched", timeline)
            self.assertIn("1200.0", raw)
            kinds = [json.loads(line)["kind"] for line in raw.splitlines()]
            for kind in (
                "model",
                "input",
                "request",
                "result",
                "summary",
                "dispatch",
                "stop",
            ):
                self.assertIn(kind, kinds)
            self.assertNotIn("flush.error", kinds)
            self.assertEqual(trace.path.stat().st_mode & 0o777, 0o700)
            for path in trace.path.iterdir():
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            async with async_playwright() as pw:
                browser = await pw.chromium.launch(
                    executable_path=os.environ.get("BUDDY_CHROME"),
                    chromium_sandbox=True,
                )
                page = await browser.new_page()
                for name in ("screen", "microphone", "reply"):
                    data = (trace.path / (name + ".webm")).read_bytes()
                    self.assertGreater(len(data), 1000)
                    await asyncio.wait_for(
                        page.evaluate(
                            """b=>new Promise((resolve,reject)=>{
                      const el=document.createElement("video");
                      el.onloadeddata=()=>resolve(true);
                      el.onerror=()=>reject(Error("decode failed"));
                      el.src=URL.createObjectURL(new Blob([Uint8Array.from(atob(b),c=>c.charCodeAt(0))]));
                    })""",
                            base64.b64encode(data).decode(),
                        ),
                        5,
                    )
                await browser.close()

    async def test_silence_never_starts_desktop_or_call(self):
        import wave

        launch = BrowserType.launch
        with tempfile.TemporaryDirectory() as root:
            wav = Path(root) / "silent.wav"
            with wave.open(str(wav), "wb") as target:
                target.setparams((1, 2, 48000, 0, "NONE", ""))
                target.writeframes(bytes(96000))

            async def fake(browser, **kwargs):
                kwargs["args"].extend(
                    [
                        "--mute-audio",
                        "--use-fake-device-for-media-stream",
                        f"--use-file-for-fake-audio-capture={wav}",
                    ]
                )
                return await launch(browser, **kwargs)

            with (
                patch.object(BrowserType, "launch", fake),
                patch("buddy.rtc.offer") as offer,
            ):
                with self.assertRaisesRegex(RuntimeError, "Kein verwertbares"):
                    await run(
                        ["must-never-start"],
                        None,
                        local=SimpleNamespace(mic="Fake Audio Input 1"),
                    )
                offer.assert_not_called()
