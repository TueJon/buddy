"""Browser checks of the provider-neutral engine with an inert adapter and desktop.

    BUDDY_CHROME=/usr/bin/google-chrome uv run --with playwright \
        python -m unittest tests.engine_checks
"""

import os
import statistics
import unittest
from pathlib import Path

from playwright.async_api import async_playwright

CODE = Path(__file__).resolve().parents[1] / "buddy"
SETUP = """async ({engine, speech, grid, boundaries, turns, pace, mask, tiles, missing, places, sharp}) => {
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  const results = window.results = {}, done = window.done = [];
  const looks = window.looks = [], shows = window.shows = [], images = window.images = {};
  window.answer = {state:"dispatched"};
  window.execute = async batch => { done.push(batch); return answer; };
  window.interruptInput = window.revoke = () => {};
  // Monitors that send nothing. Every other one shows the same picture.
  const silent = window.silent = new Set(missing);
  // The object is a textured square on a plain screen.
  const screen = new OffscreenCanvas(1440, 900), ctx = screen.getContext("2d");
  window.object = {x:700, y:450};
  const encoder = new VideoEncoder({error:e => { throw e; }, output:chunk => {
    const data = new Uint8Array(chunk.byteLength);
    chunk.copyTo(data);
    const frame = {key:chunk.type === "key", ts:chunk.timestamp, v:btoa(String.fromCharCode(...data))};
    for (const [index] of (tiles || [0]).entries())
      if (!silent.has(index)) window.push({...frame, index});
  }});
  encoder.configure({codec:"vp8", width:1440, height:900, bitrate:4e6, latencyMode:"realtime"});
  const adapter = (config, media, emit) => {
    window.emit = emit;
    window.media = media;
    return {boundaries, grid, pace, open:() => emit("ready"), close() {}, cancel() {},
      result:(call, payload, image) => { images[call.id] = image?.(60000) || null; results[call.id] = payload; },
      ...(turns ? {look:image => looks.push(image(60000)), show:image => shows.push(image(60000))} : {})};
  };
  await (0, eval)(engine)({local:true, pictures:turns, patience:300, mask, tiles, missing, places, provider:{sharp}}, adapter, (0, eval)(speech));
  let first = true;
  window.renew = () => { first = true; };
  setInterval(() => {
    ctx.fillStyle = "#dde"; ctx.fillRect(0, 0, 1440, 900);
    const {x, y} = window.object;
    ctx.fillStyle = "#a21"; ctx.fillRect(x - 24, y - 24, 48, 48);
    ctx.fillStyle = "#fff"; ctx.fillRect(x - 12, y - 14, 10, 20); ctx.fillRect(x + 4, y - 4, 12, 8);
    const frame = new VideoFrame(screen, {timestamp:Math.round(performance.now() * 1000)});
    // What a still picture of this moment shows.
    window.still = {ts:frame.timestamp, x, y};
    encoder.encode(frame, {keyFrame:first});
    window.drawn = (window.drawn || 0) + 1;
    first = false;
    frame.close();
  }, 33);
  window.sleep = sleep;
  window.ask = async (id, ...steps) => {
    emit("call", {id, name:"input", args:{steps, scope:"application"}});
    while (!results[id]) await sleep(10);
    return results[id];
  };
  while (stats.frames < 5) await sleep(20);
}"""


# A far end that opens its own "events" channel and only listens there, like Gemini.
WIRE = """async ({adapter}) => {
  const got = [], events = [], wait = ms => new Promise(r => setTimeout(r, ms));
  const far = new RTCPeerConnection(), ac = new AudioContext();
  const own = far.createDataChannel("events");
  own.onmessage = ({data}) => got.push(JSON.parse(data));
  const media = {
    audio:ac.createMediaStreamDestination().stream.getAudioTracks()[0],
    video:document.createElement("canvas").captureStream().getVideoTracks()[0],
    play() {},
    async offer(sdp) {
      await far.setRemoteDescription({type:"offer", sdp});
      await far.setLocalDescription(await far.createAnswer());
      while (far.iceGatheringState !== "complete") await wait(10);
      return far.localDescription.sdp;
    },
  };
  const near = (0, eval)(adapter)({turns:true}, media, (kind, data) => {
    events.push(kind);
    if (kind === "call") near.result(data, {state:"sent"}, () => "data:image/jpeg;base64,QUJD");
  });
  await near.open();
  while (own.readyState !== "open") await wait(10);
  await wait(200);
  own.send(JSON.stringify({event_type:"function_call", call_id:"c", name:"input", arguments:"{}"}));
  own.send(JSON.stringify({event_type:"interaction.status_update", status:"idle"}));
  for (let i = 0; i < 100 && got.length < 2; i++) await wait(20);
  return [got, events];
}"""


class EngineChecks(unittest.IsolatedAsyncioTestCase):
    async def play(
        self,
        script,
        *,
        grid=1000,
        boundaries=False,
        turns=False,
        pace=None,
        mask=None,
        tiles=None,
        missing=None,
        places=None,
        sharp=False,
    ):
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(
                executable_path=os.environ.get("BUDDY_CHROME"),
                chromium_sandbox=True,
                args=["--mute-audio", "--autoplay-policy=no-user-gesture-required"],
            )
            page = await browser.new_page()
            await page.route(
                "http://127.0.0.1:48999/",
                lambda r: r.fulfill(content_type="text/html", body="<body></body>"),
            )
            await page.goto("http://127.0.0.1:48999/")
            await page.evaluate(
                SETUP,
                {
                    "engine": (CODE / "engine.js").read_text(),
                    "speech": (CODE / "speech.js").read_text(),
                    "grid": grid,
                    "boundaries": boundaries,
                    "turns": turns,
                    "pace": pace,
                    "mask": mask,
                    "tiles": tiles,
                    "missing": missing,
                    "places": places,
                    "sharp": sharp,
                },
            )
            result = await page.evaluate(script)
            await browser.close()
            return result

    async def test_spelling_never_skips_the_coordinate_projection(self):
        states, done = await self.play("""async () => {
          const out = [];
          for (const [i, step] of ["click 100 200 ", " double  300\\t400", "Click 500 500",
              "click 500.5 500", "click 500 500 7", "drag 1 2 3"].entries())
            out.push((await ask("c" + i, step)).state);
          return [out, done.map(b => b.steps[0])];
        }""")
        self.assertEqual(states, ["sent", "sent"] + ["blocked"] * 4)
        self.assertEqual(done, ["click 144 180", "double 432 360"])

    async def test_only_positions_from_a_sharp_picture_have_decimals(self):
        steps = ["click 700.50 450.25", "scroll 100.00 200.50 -3", "drag 10.00 10.00 90.50 90.50",
                 "click 100 200", "click 100.5 200.5", "click 1 100 200", "Click 100.00 200.00"]
        script = """async () => {
          const out = [];
          for (const [i, step] of STEPS.entries()) out.push((await ask("c" + i, step)).state);
          return [out, done.map(b => b.steps[0])];
        }""".replace("STEPS", repr(steps))
        states, done = await self.play(script, grid=None, sharp=True)
        self.assertEqual(states, ["sent"] * 3 + ["blocked"] * 4)
        self.assertEqual(done, steps[:3])
        states, done = await self.play(script, grid=None)
        self.assertEqual((states.index("sent"), done), (3, [steps[3]]))

    async def test_a_moved_target_is_followed_with_decimals(self):
        pressed, now = await self.play("""async () => {
          const from = performance.now(), path = [];
          setInterval(() => {
            const at = performance.now() - from;
            object.x = 100 + 0.12 * at;
            path.push([at, object.x]);
          }, 10);
          await sleep(2500);
          const old = stats.lastSent;
          while (stats.lastSent === old) await sleep(5);
          const aimed = object.x;
          await ask("c1", "click 60.50 60.50");
          await sleep(60);
          const at = performance.now() - from;
          await ask("c2", `click ${aimed.toFixed(2)} 450.50`);
          return [done[1]?.steps[0], path.findLast(p => p[0] < at)[1]];
        }""", grid=None, turns=True, pace=1000, sharp=True)
        self.assertRegex(str(pressed), r"^click \d+\.\d\d \d+\.\d\d$")
        self.assertLess(abs(float(pressed.split()[1]) - now), 40, (pressed, now))

    # A step with the time of the still picture that it was aimed in, or without one.
    ACT = """
          let calls = 0;
          const act = async (response, step, ...stamps) => {
            const id = response + ++calls;
            emit("call", {id, name:"input", args:{steps:[step], scope:"application"}, response,
              stamps:stamps.length ? stamps : undefined});
            while (!results[id]) await sleep(5);
            return results[id].reason || done.at(-1).steps[0];
          };"""

    async def test_a_moving_target_is_followed_from_the_still_picture(self):
        aimed, pressed, now = await self.play(
            """async () => {
          %s
          const from = performance.now(), path = [];
          setInterval(() => {
            const at = performance.now() - from;
            object.x = 100 + 0.12 * at;
            path.push([at, object.x]);
          }, 10);
          await sleep(1500);
          emit("begin", {response:"r", picture:true});
          // The still picture comes from a second look, long after the start of the answer.
          await sleep(1200);
          const {ts, x, y} = still;
          await sleep(900);
          const at = performance.now() - from;
          return [x, await act("r", `click ${x.toFixed(2)} ${y.toFixed(2)}`, ts), path.findLast(p => p[0] < at)[1]];
        }"""
            % self.ACT,
            grid=None,
            boundaries=True,
            sharp=True,
        )
        self.assertRegex(pressed, r"^click \d+\.\d\d \d+\.\d\d$")
        self.assertGreater(now - aimed, 100)
        self.assertLess(abs(float(pressed.split()[1]) - now), 40, (aimed, pressed, now))

    async def test_what_moved_before_the_still_picture_is_clicked_where_it_was_seen(self):
        x, there, empty, unknown, later = await self.play(
            """async () => {
          %s
          object.x = 300;
          await sleep(1500);
          emit("begin", {response:"r", picture:true});
          await sleep(200);
          const from = performance.now();
          while (object.x < 420) { object.x = Math.min(420, 300 + 0.2 * (performance.now() - from)); await sleep(10); }
          await sleep(500);
          const {ts, x, y} = still, out = [x];
          await sleep(300);
          out.push(await act("r", `click ${x.toFixed(2)} ${y.toFixed(2)}`, ts));
          // The object has left this place, and the still picture shows that already.
          out.push(await act("r", "click 300.50 450.50", ts), await act("r", "click 300.50 450.50", null));
          // The video has nothing as new as this picture, so it can say nothing against it.
          return [...out, await act("r", "click 900.50 700.50", ts + 1e9)];
        }"""
            % self.ACT,
            grid=None,
            boundaries=True,
            sharp=True,
        )
        self.assertEqual((there, empty), (f"click {x:.2f} 450.00", "click 300.50 450.50"))
        self.assertEqual(later, "click 900.50 700.50")
        # From the start of the answer alone it looks as if the target had moved on.
        self.assertNotEqual(unknown, empty)

    async def test_a_target_that_vanished_after_the_still_picture_is_refused(self):
        reason = await self.play(
            """async () => {
          %s
          object.x = 300;
          await sleep(1200);
          emit("begin", {response:"r", picture:true});
          const {ts} = still;
          await sleep(300);
          object.x = -200;
          await sleep(500);
          return await act("r", "click 300.50 450.50", ts);
        }"""
            % self.ACT,
            grid=None,
            boundaries=True,
            sharp=True,
        )
        self.assertIn("changed or moved after your view", reason)

    # The object moves on before the still picture and again after it.
    GLIDE = """
          const glide = async (to, ms) => {
            const start = object.x, from = performance.now();
            for (let at; (at = performance.now() - from) < ms; await sleep(8))
              object.x = start + (to - start) * at / ms;
            object.x = to;
          };
          const visit = async (first, seen, last, ...stamps) => {
            object.x = first;
            await sleep(1500);
            emit("begin", {response:"r", picture:true});
            await glide(seen, 220);
            await sleep(40);
            const {ts} = still;
            await sleep(300);
            await glide(last, 400);
            await sleep(400);
            return ts;
          };"""

    async def test_an_empty_place_is_not_taken_for_the_object_beside_it(self):
        # The place was free in the still picture and is under the object now.
        for name, way, place, tiles in (
            ("beside", (300, 334, 300), 292, None),
            ("at the edge of the monitor", (36, 64, 36), 22, None),
            ("on the next monitor", (48, 104, 48), 742, [[0, 0, 720, 900], [720, 0, 720, 900]]),
        ):
            with self.subTest(name):
                result, state = await self.play(
                    """async () => {
                  %s
                  %s
                  const ts = await visit(%d, %d, %d), step = "click %d.00 470.00";
                  emit("call", {id:"x", name:"input", args:{steps:[step], scope:"application"}, response:"r", stamps:[ts, ts]});
                  for (let i = 0; i < 300 && !results.x; i++) await sleep(10);
                  return [results.x?.reason || done.at(-1)?.steps[0] || "no result", await act("r", "click 900.50 700.50", null, null)];
                }"""
                    % (self.ACT, self.GLIDE, *way, place),
                    grid=None,
                    boundaries=True,
                    tiles=tiles,
                    sharp=True,
                )
                self.assertIn("changed or moved after your view", result)
                self.assertEqual(state, "click 900.50 700.50")

    async def test_a_place_that_was_covered_in_the_still_picture_is_refused(self):
        first, second = await self.play(
            """async () => {
          %s
          const push = window.push;
          let ts = 0;
          window.push = frame => { ts = frame.ts; push(frame); };
          object.x = 740;
          await sleep(1200);
          // The screen rests from here on, so no new frame shows that the window went away.
          window.push = () => {};
          await sleep(200);
          emit("begin", {response:"r", picture:true});
          await sleep(200);
          cover([null]);
          await sleep(800);
          const first = await act("r", "click 740.50 450.50", ts);
          emit("begin", {response:"s", picture:true});
          return [first, await act("s", "click 740.50 450.50", ts)];
        }"""
            % self.ACT,
            grid=None,
            boundaries=True,
            mask=[[640, 350, 200, 200]],
            sharp=True,
        )
        self.assertIn("changed or moved after your view", first)
        self.assertEqual(second, "click 740.50 450.50")

    async def test_a_place_that_never_rests_is_clicked_at_the_third_request(self):
        states = await self.play(
            """async () => {
          %s
          object.x = 300;
          await sleep(1000);
          const out = [];
          for (const [i, x] of [600, 300, 600].entries()) {
            // Every answer starts right after the refusal, while the screen still rests.
            emit("begin", {response:"r" + i, picture:true});
            const {ts} = still;
            await sleep(400);
            object.x = x;
            await sleep(500);
            out.push(await act("r" + i, "click 300.50 450.50", ts));
          }
          return out;
        }"""
            % self.ACT,
            grid=None,
            boundaries=True,
            sharp=True,
        )
        self.assertTrue(all("Look at the current screen" in state for state in states[:2]), states)
        self.assertEqual(states[2], "click 300.50 450.50")

    async def test_a_late_monitor_is_known_from_its_still_picture(self):
        states = await self.play(
            """async () => {
          %s
          emit("begin", {response:"r", picture:true});
          await sleep(20);
          %s
          const {ts} = still;
          await sleep(100);
          return [await act("r", "click 900.50 100.50", null, null), await act("r", "click 900.50 100.50", ts, ts, 1)];
        }"""
            % (self.ACT, self.JOIN),
            grid=None,
            boundaries=True,
            tiles=self.GRID,
            missing=[1],
            sharp=True,
        )
        self.assertIn("no picture of that monitor when you chose", states[0])
        self.assertEqual(states[1], "click 900.50 100.50")

    async def test_quick_retries_get_through_after_a_correction(self):
        blocked, places = await self.play("""async () => {
          emit("heard", {id:"u", text:"Nein, das blaue Fenster bitte"});
          const from = performance.now();
          let n = 0;
          while (performance.now() - from < 2500 && !done.length)
            { await ask("c" + n, `click ${100 + 60 * n++} 200`); await sleep(120); }
          return [n - 1, done.map(b => b.steps[0])];
        }""")
        self.assertGreaterEqual(blocked, 1)
        self.assertEqual(len(places), 1)

    async def test_object_at_rest_for_a_quarter_second_is_pressed_without_lead(self):
        errors = await self.play(
            """async () => {
          const out = [];
          for (let i = 1; i <= 7; i++) {
            object.x = 300;
            await sleep(700);
            const from = performance.now(), stop = 1000 + 23 * i, sent = [];
            let last = stats.lastSent;
            await new Promise(ok => { const t = setInterval(() => {
              const at = performance.now() - from;
              object.x = 300 + 0.3 * Math.min(at, stop);
              if (stats.lastSent !== last) { last = stats.lastSent; sent.push([at, object.x]); }
              if (at > stop) { clearInterval(t); ok(); }
            }, 10); });
            // A busy host shows the stop late. The 260 ms start when it is on the screen.
            const shown = drawn + 1, stopped = performance.now();
            while (stats.frames < shown && performance.now() - stopped < 3000) await sleep(5);
            await sleep(260);
            const n = done.length, seen = sent.findLast(p => p[0] < stop - 250)[1];
            await ask("c" + i, `click ${Math.round(seen)} 450`);
            if (done.length > n) out.push(Number(done.at(-1).steps[0].split(" ")[1]) - object.x);
          }
          return out;
        }""",
            grid=None,
        )
        # Which sent picture the model aimed from is a guess, so one press varies by some
        # 35 pixels at this speed. A lead would move all of them 45 pixels ahead. Sooner
        # after the stop some of that lead can remain.
        self.assertGreaterEqual(len(errors), 4, errors)
        self.assertLess(abs(statistics.median(errors)), 25, errors)

    async def test_a_quick_call_is_followed_from_the_picture_before_the_last_input(
        self,
    ):
        aimed, pressed, now = await self.play(
            """async () => {
          const from = performance.now(), path = [];
          setInterval(() => {
            const at = performance.now() - from;
            object.x = 100 + 0.12 * at;
            path.push([at, object.x]);
          }, 10);
          await sleep(2500);
          // The last video frame before the first input. The model aims from it, while a
          // newer picture of the effect has only just been sent.
          const old = stats.lastSent;
          while (stats.lastSent === old) await sleep(5);
          const aimed = object.x;
          await ask("c1", "click 60 60");
          await sleep(60);
          const at = performance.now() - from;
          await ask("c2", `click ${Math.round(aimed)} 450`);
          return [aimed, done[1]?.steps[0], path.findLast(p => p[0] < at)[1]];
        }""",
            grid=None,
            turns=True,
            pace=1000,
        )
        self.assertGreater(now - aimed, 100)
        self.assertLess(abs(int(pressed.split()[1]) - now), 40, (aimed, pressed, now))

    async def test_a_changed_screen_starts_at_most_three_unanswered_turns(self):
        early, looks, image, sharp, more = await self.play(
            """async () => {
          object.x = 300;
          await sleep(900);
          const early = looks.length;
          await ask("c1", "click 500 500");
          for (let i = 0; i < 5; i++) { object.x += 150; await sleep(700); }
          const count = looks.length;
          await ask("c2", "click 200 200");
          object.x = 400;
          await sleep(900);
          return [early, count, Boolean(looks[0]), Boolean(images.c1), looks.length - count];
        }""",
            turns=True,
        )
        # Nothing before the first action, and a new call allows new turns.
        self.assertEqual((early, looks, image, sharp), (0, 3, True, True))
        self.assertGreaterEqual(more, 1)

    async def test_a_stop_ends_the_looks(self):
        looks, stopped = await self.play(
            """async () => {
          await ask("c1", "click 500 500");
          emit("heard", {id:"s", text:"Top."});
          for (let i = 0; i < 4; i++) { object.x -= 150; await sleep(500); }
          return [looks.length, stats.stopped];
        }""",
            turns=True,
        )
        self.assertEqual((looks, stopped), (0, "voice"))

    async def test_gemini_is_answered_on_the_channel_it_opened(self):
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(
                executable_path=os.environ.get("BUDDY_CHROME"), chromium_sandbox=True
            )
            page = await browser.new_page()
            code = (CODE / "providers" / "gemini.js").read_text()
            got, events = await page.evaluate(WIRE, {"adapter": code})
            await browser.close()
        self.assertEqual([m["event_type"] for m in got], ["function_result", "input"])
        # The picture is never part of the result and must not wait in the queue.
        self.assertEqual(got[0]["result"], {"state": "sent"})
        self.assertEqual(got[1]["mode"], "immediate")
        self.assertEqual(got[1]["content"][1]["data"], "QUJD")
        self.assertIn("idle", events)

    async def test_the_own_window_is_neither_seen_nor_clicked(self):
        first, hidden, second, shown, third, count = await self.play(
            """async () => {
          const pixel = async id => {
            const image = new Image();
            image.src = images[id];
            await image.decode();
            const c = document.createElement("canvas").getContext("2d");
            c.drawImage(image, -720, -450);
            return [...c.getImageData(0, 0, 1, 1).data].slice(0, 3);
          };
          object.x = 740;
          await sleep(300);
          const first = (await ask("c1", "click 500 500")).reason, hidden = await pixel("c1");
          // The window moves away while the screen rests and no new frame arrives.
          window.push = () => {};
          cover([[100, 100, 50, 50]]);
          await sleep(200);
          const second = (await ask("c2", "click 500 500")).reason, shown = await pixel("c2");
          await sleep(300);
          return [first, hidden, second, shown, (await ask("c3", "click 500 500")).state, done.length];
        }""",
            turns=True,
            mask=[[600, 350, 200, 200]],
        )
        self.assertIn("status window covers", first)
        self.assertTrue(all(abs(v - 128) < 4 for v in hidden), hidden)
        # A place the model could not see until now needs a look first.
        self.assertIn("target changed", second)
        self.assertGreater(shown[0], 120)
        self.assertLess(shown[1], 80)
        self.assertEqual((third, count), ("sent", 1))

    async def test_a_monitor_without_a_picture_stays_dark_until_it_joins(self):
        before, dark, after, bright, refused, soon, later, done = await self.play(
            """async () => {
          const pixel = async id => {
            const bitmap = await createImageBitmap(await (await fetch(images[id])).blob());
            const flat = new OffscreenCanvas(bitmap.width, bitmap.height).getContext("2d");
            flat.drawImage(bitmap, 0, 0);
            const at = x => [...flat.getImageData(bitmap.width * x, bitmap.height * 0.1, 1, 1).data];
            return [at(0.05), at(0.95)];
          };
          // The worker of this test takes everything, so every refusal is the engine's own.
          const states = async (name, ...steps) => {
            const out = [];
            for (const [i, step] of steps.entries()) out.push(await ask(name + i, step));
            return out.map(r => r.reason || r.state);
          };
          const before = [...stats.missing];
          const refused = await states("a", "click 100 100", "scroll 100 100 3", "drag 900 100 100 100", "scroll 900 100 3");
          const dark = await pixel("a0");
          // A decoder needs a key frame first, as the capture sends one to a late monitor.
          renew();
          silent.clear();
          while (stats.missing.length) await sleep(20);
          await sleep(200);
          // These were decided on a picture that still showed the monitor dark.
          const soon = await states("b", "scroll 100 120 3", "scroll 900 120 3");
          await sleep(2000);
          const later = await states("c", "click 100 100", "scroll 100 140 3");
          return [before, dark, [...stats.missing], await pixel("c0"), refused, soon, later, done.map(b => b.steps[0])];
        }""",
            grid=None,
            turns=True,
            tiles=[[0, 0, 720, 900], [720, 0, 720, 900]],
            missing=[0],
        )
        self.assertEqual((before, after), ([0], []))
        self.assertTrue(all(v < 60 for v in dark[0][:3]), dark)
        for pixel in (dark[1], *bright):
            self.assertTrue(all(v > 200 for v in pixel[:3]), (dark, bright))
        for reason in refused[:3]:
            self.assertIn("no picture of that monitor yet", reason)
        self.assertIn("no picture of that monitor when you chose", soon[0])
        self.assertEqual((refused[3], soon[1], later), ("sent", "sent", ["sent"] * 2))
        self.assertEqual(
            done,
            [
                "scroll 900 100 3",
                "scroll 900 120 3",
                "click 100 100",
                "scroll 100 140 3",
            ],
        )

    # Four monitors, the one at the top right is late.
    GRID = [
        [0, 0, 720, 450],
        [720, 0, 720, 450],
        [0, 450, 720, 450],
        [720, 450, 720, 450],
    ]
    JOIN = "renew(); silent.clear(); while (stats.missing.length) await sleep(5);"

    async def test_a_drag_may_not_cross_a_monitor_without_a_picture(self):
        reasons, done = await self.play(
            """async () => {
          const out = [];
          for (const [i, step] of ["drag 400 50 1200 500", "drag 400 800 1200 500"].entries())
            out.push(await ask("c" + i, step));
          return [out.map(r => r.reason || r.state), done.map(b => b.steps[0])];
        }""",
            grid=None,
            tiles=self.GRID,
            missing=[1],
        )
        self.assertIn("no picture of that monitor yet", reasons[0])
        self.assertEqual((reasons[1], done), ("sent", ["drag 400 800 1200 500"]))

    async def test_a_drag_between_monitors_crosses_only_what_lies_between_them(self):
        # In the video the second monitor is right of the first and the third below it.
        row = [[1920 * n, 0, 1920, 1080] for n in range(4)]
        script = """async () => {
          const out = [];
          for (const [i, step] of STEPS.entries()) out.push(await ask("c" + i, step));
          return out.map(r => r.reason || r.state);
        }""".replace("STEPS", repr(["drag 1300 100 100 500", "drag 100 100 100 500"]))
        free, over = await self.play(script, grid=None, tiles=self.GRID, places=row, missing=[1])
        # It starts on the hidden one, and the way from the first to the third crosses it.
        self.assertIn("no picture of that monitor yet", free)
        self.assertIn("no picture of that monitor yet", over)
        states = await self.play(script, grid=None, tiles=self.GRID, places=row, missing=[3])
        self.assertEqual(states, ["sent", "sent"])

    async def test_a_response_knows_a_late_monitor_only_from_its_own_picture(self):
        states = await self.play(
            """async () => {
          const act = async (response, step) => {
            const id = response + step;
            emit("call", {id, name:"input", args:{steps:[step], scope:"application"}, response});
            while (!results[id]) await sleep(5);
            return results[id].reason || results[id].state;
          };
          emit("begin", {response:"old", picture:true});
          await sleep(20);
          %s
          await sleep(150);  // The engine keeps a view of the screen every 66 ms.
          emit("begin", {response:"new", picture:true});
          emit("begin", {response:"stream"});
          return [await act("new", "click 900 100"), await act("stream", "click 900 200"), await act("old", "click 900 300")];
        }"""
            % self.JOIN,
            grid=None,
            boundaries=True,
            tiles=self.GRID,
            missing=[1],
        )
        # A snapshot is exact. What a video stream has shown is only known after a while.
        self.assertEqual(states[0], "sent")
        for reason in states[1:]:
            self.assertIn("no picture of that monitor when you chose", reason)

    async def test_an_answer_of_unknown_age_is_refused_once_on_a_late_monitor(self):
        states = await self.play(
            """async () => {
          %s
          await sleep(2000);
          const out = [];
          for (const [i, step] of ["click 100 100", "click 900 100", "click 900 100"].entries()) {
            out.push(await ask("c" + i, step));
            await sleep(300);
          }
          return out.map(r => r.reason || r.state);
        }"""
            % self.JOIN,
            grid=None,
            tiles=self.GRID,
            missing=[1],
        )
        self.assertEqual((states[0], states[2]), ("sent", "sent"))
        self.assertIn("no picture of that monitor when you chose", states[1])

    async def test_the_second_look_enlarges_the_spot_and_marks_it(self):
        spots = await self.play("""async () => {
          const out = [];
          for (const [x, y, wide] of [[700, 450, false], [5, 5, false], [700, 450, true]]) {
            const picture = new Image();
            picture.src = media.closeup(x, y, wide);
            await picture.decode();
            const c = new OffscreenCanvas(picture.width, picture.height), pen = c.getContext("2d");
            pen.drawImage(picture, 0, 0);
            const zoom = wide ? 1.5 : 2, cx = x === 5 ? 10 : c.width / 2, cy = y === 5 ? 10 : c.height / 2;
            const color = (x, y) => [...pen.getImageData(x, y, 1, 1).data.slice(0, 3)];
            out.push([c.width, c.height, color(cx + 26 * zoom, cy), color(cx + 20 * zoom, cy)]);
          }
          return out;
        }""")
        self.assertEqual([s[:2] for s in spots], [[960, 600], [960, 600], [1440, 900]])
        # Inside the ring is the object, in the corner the plain screen.
        square, plain = (170, 34, 17), (221, 221, 238)
        for (*_, ring, inside), wanted in zip(spots, (square, plain, square)):
            self.assertGreater(ring[0], 200, spots)
            self.assertLess(ring[1] + ring[2], 120, spots)
            # JPEG rings a little beside the grey edge of the monitor.
            self.assertTrue(all(abs(a - b) < 32 for a, b in zip(inside, wanted)), spots)

    async def test_only_the_first_refused_repetition_sends_a_picture(self):
        first, second, sent, blocked = await self.play(
            """async () => {
          await ask("c1", "click 500 500");
          answer = {state:"blocked", reason:"repeated input"};
          const first = await ask("c2", "click 500 500");
          const second = await ask("c3", "click 500 500");
          answer = {state:"blocked", reason:"other"};
          const blocked = (await ask("c4", "click 500 500")).state;
          return [first, second, [!!images.c2, !!images.c3], blocked];
        }""",
            turns=True,
        )
        self.assertTrue(first["repeated"] and second["repeated"])
        self.assertIn("aim there", first["next"])
        self.assertIn("wait for the next [screen] message", second["next"])
        self.assertEqual((sent, blocked), ([True, False], "blocked"))


if __name__ == "__main__":
    unittest.main()
