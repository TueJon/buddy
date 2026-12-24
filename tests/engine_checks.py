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
SETUP = """async ({engine, speech, grid, boundaries, turns, pace, mask}) => {
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  const results = window.results = {}, done = window.done = [];
  const looks = window.looks = [], shows = window.shows = [], images = window.images = {};
  window.answer = {state:"dispatched"};
  window.execute = async batch => { done.push(batch); return answer; };
  window.interruptInput = window.revoke = () => {};
  // The object is a textured square on a plain screen.
  const screen = new OffscreenCanvas(1440, 900), ctx = screen.getContext("2d");
  window.object = {x:700, y:450};
  const encoder = new VideoEncoder({error:e => { throw e; }, output:chunk => {
    const data = new Uint8Array(chunk.byteLength);
    chunk.copyTo(data);
    window.push({key:chunk.type === "key", ts:chunk.timestamp, v:btoa(String.fromCharCode(...data))});
  }});
  encoder.configure({codec:"vp8", width:1440, height:900, bitrate:4e6, latencyMode:"realtime"});
  const adapter = (config, media, emit) => {
    window.emit = emit;
    window.media = media;
    return {boundaries, grid, pace, open:() => emit("ready"), close() {}, cancel() {},
      result:(call, payload, image) => { images[call.id] = image?.(60000) || null; results[call.id] = payload; },
      ...(turns ? {look:image => looks.push(image(60000)), show:image => shows.push(image(60000))} : {})};
  };
  await (0, eval)(engine)({local:true, pictures:turns, patience:300, mask}, adapter, (0, eval)(speech));
  let first = true;
  setInterval(() => {
    ctx.fillStyle = "#dde"; ctx.fillRect(0, 0, 1440, 900);
    const {x, y} = window.object;
    ctx.fillStyle = "#a21"; ctx.fillRect(x - 24, y - 24, 48, 48);
    ctx.fillStyle = "#fff"; ctx.fillRect(x - 12, y - 14, 10, 20); ctx.fillRect(x + 4, y - 4, 12, 8);
    const frame = new VideoFrame(screen, {timestamp:Math.round(performance.now() * 1000)});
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
        self, script, *, grid=1000, boundaries=False, turns=False, pace=None, mask=None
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
            self.assertTrue(all(abs(a - b) < 25 for a, b in zip(inside, wanted)), spots)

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
