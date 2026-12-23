// Stream every spoken task in real time to the recognizer of the app and note when each piece of text arrives.
// Only for the synthetic voices of voices.py. node listen.mjs WAVS DELAY OUT.json    about $0.20
import fs from "node:fs";
const [folder, delay, target] = process.argv.slice(2);
const names = fs.readdirSync(folder).filter(f => f.endsWith(".wav")).map(f => f.slice(0, -4));
const texts = JSON.parse(fs.readFileSync(`${folder}/texts.json`));
const session = {type:"transcription", audio:{input:{format:{type:"audio/pcm", rate:24000}, transcription:{model:"gpt-live-transcribe",
  languages:["de"], prompt:"Ein Nutzer steuert seinen Computer mit gesprochenen Befehlen auf Deutsch, mit englischen Fachwörtern.",
  delay, keywords:["Terminal","Tab","Desktop","Workspace","Browser","Buddy"]}, turn_detection:null}}};
let streamed = 0;
async function one(name) {
  const wav = fs.readFileSync(`${folder}/${name}.wav`), size = 2400;
  let pcm = wav.subarray(wav.indexOf("data") + 8);
  const level = i => { let sum = 0; for (let k = i * size; k < Math.min(pcm.length - 1, (i + 1) * size); k += 2) sum += pcm.readInt16LE(k) ** 2; return Math.sqrt(sum / (size / 2)); };
  let last = Math.floor(pcm.length / size) - 1, lead = 0;
  while (last > 0 && level(last) < 300) last--;
  while (lead < last && level(lead) < 300) lead++;
  // A microphone always hears the room first, so a second of faint noise comes before the voice. Times count from the voice.
  const before = 20, room = Buffer.alloc(before * size);
  for (let k = 0; k < room.length; k += 2) room.writeInt16LE(Math.round((Math.random() - 0.5) * 40), k);
  lead = Math.max(0, lead - 3);
  pcm = Buffer.concat([room, pcm.subarray(lead * size, (last + 1) * size)]);
  const r = await fetch("https://api.openai.com/v1/realtime/client_secrets", {method:"POST",
    headers:{Authorization:"Bearer " + process.env.OPENAI_API_KEY, "Content-Type":"application/json"}, body:JSON.stringify({session})});
  const secret = await r.json();
  if (!secret.value) throw new Error(JSON.stringify(secret).slice(0, 150));
  return new Promise((resolve, reject) => {
    const ws = new WebSocket("wss://api.openai.com/v1/realtime?intent=transcription", ["realtime", "openai-insecure-api-key." + secret.value]);
    const words = []; let begun = 0, item = null;
    ws.onerror = () => reject(new Error("socket"));
    ws.onmessage = ({data}) => {
      const m = JSON.parse(data);
      if (m.type === "session.created" && !begun) {
        begun = performance.now();
        const blocks = Math.ceil(pcm.length / size), total = blocks + 44;
        let i = 0, talking = false, quiet = 0;
        const timer = setInterval(() => {
          while (i < total && i * 50 <= performance.now() - begun - 50) {
            let block = pcm.subarray(i * size, (i + 1) * size);
            if (block.length < size) block = Buffer.concat([block, Buffer.alloc(size - block.length)]);
            const loud = i < blocks && level(i) > 300;
            i++;
            ws.send(JSON.stringify({type:"input_audio_buffer.append", audio:block.toString("base64")}));
            if (loud) { talking = true; quiet = 0; }
            else if (talking && ++quiet === 6) { talking = false; ws.send('{"type":"input_audio_buffer.commit"}'); }
          }
          if (i >= total) { clearInterval(timer); streamed += total * 0.05; ws.close(); resolve({end:(blocks - before) * 50, words:words.map(([t, w]) => [t - before * 50, w])}); }
        }, 10);
      }
      if (m.type.endsWith("input_audio_transcription.delta") && m.delta) {
        words.push([Math.round(performance.now() - begun), (item && item !== m.item_id ? " " : "") + m.delta]);
        item = m.item_id;
      }
    };
  });
}
const out = fs.existsSync(target) ? JSON.parse(fs.readFileSync(target)) : {};
const key = n => /^\d/.test(n) ? n : texts[n];
for (let i = names.length; i--;) if (out[key(names[i])]) names.splice(i, 1);
await Promise.all([...Array(9)].map(async () => {
  while (names.length) {
    const name = names.shift();
    for (let k = 0; k < 3 && !out[key(name)]; k++)
      try { out[key(name)] = await one(name); } catch (e) { if (k === 2) console.log(name, e.message); await new Promise(r => setTimeout(r, 1500)); }
  }
}));
fs.writeFileSync(target, JSON.stringify(out));
const lag = Object.values(out).map(o => o.words.at(-1)?.[0] - o.end).filter(Number.isFinite).sort((a, b) => a - b);
console.log(delay, Object.keys(out).length, "spoken, last word after the end of speech: median", lag[lag.length >> 1], "p90", lag[Math.floor(lag.length * 0.9)], `${Math.round(streamed)} s, about $${(streamed / 60 * 0.017).toFixed(2)}`);
