// When does each word of a synthetic voice appear? node words.mjs SPEECH.wav DELAY [quiet blocks before commit]
import fs from "node:fs";
const [file, delay, hush = "6"] = process.argv.slice(2);
const wav = fs.readFileSync(file), pcm = wav.subarray(wav.indexOf("data") + 8);
const session = {type:"transcription", audio:{input:{format:{type:"audio/pcm", rate:24000}, transcription:{model:"gpt-live-transcribe",
  languages:["de"], prompt:"Ein Nutzer steuert seinen Computer mit gesprochenen Befehlen auf Deutsch, mit englischen Fachwörtern.",
  delay, keywords:["Terminal","Tab","Desktop","Workspace","Browser","Buddy"]}, turn_detection:null}}};
const r = await fetch("https://api.openai.com/v1/realtime/client_secrets", {method:"POST",
  headers:{Authorization:"Bearer " + process.env.OPENAI_API_KEY, "Content-Type":"application/json"}, body:JSON.stringify({session})});
const secret = await r.json();
if (!secret.value) { console.log(delay, "refused:", JSON.stringify(secret).slice(0, 200)); process.exit(); }
const ws = new WebSocket("wss://api.openai.com/v1/realtime?intent=transcription", ["realtime", "openai-insecure-api-key." + secret.value]);
let begun = 0; const out = [];
ws.onmessage = ({data}) => {
  const m = JSON.parse(data);
  if (m.type === "session.created" && !begun) start();
  if (m.type.endsWith("input_audio_transcription.delta")) out.push([Math.round(performance.now() - begun), m.delta]);
  if (m.type === "error") console.log(m.error?.message);
};
function start() {
  begun = performance.now();
  const size = 2400, total = Math.ceil(pcm.length / size) + 60;
  let i = 0, talking = false, quiet = 0;
  const timer = setInterval(() => {
    while (i < total && i * 50 <= performance.now() - begun - 50) {
      let block = pcm.subarray(i * size, (i + 1) * size);
      if (block.length < size) block = Buffer.concat([block, Buffer.alloc(size - block.length)]);
      i++;
      ws.send(JSON.stringify({type:"input_audio_buffer.append", audio:block.toString("base64")}));
      let sum = 0; for (let k = 0; k < size; k += 2) sum += block.readInt16LE(k) ** 2;
      if (Math.sqrt(sum / (size / 2)) > 300) { talking = true; quiet = 0; }
      else if (talking && ++quiet === Number(hush)) { talking = false; ws.send('{"type":"input_audio_buffer.commit"}'); }
    }
    if (i >= total) { clearInterval(timer); ws.close(); console.log(delay, "commit after", hush * 50, "ms:", out.map(([t, w]) => (t / 1000).toFixed(2) + w).join(" |")); process.exit(); }
  }, 10);
}
