// Applies the host's speech rules to transcripts: node voice_rules.js < lines.json
// A mark is an immediate pause, which may turn out to have been unnecessary.
const fs = require("fs"), path = require("path");
const speech = eval(fs.readFileSync(path.join(__dirname, "../buddy/speech.js"), "utf8"));
const lines = JSON.parse(fs.readFileSync(0, "utf8"));
console.log(JSON.stringify(lines.map(text => {
  const words = speech.plain(text).split(" ");
  // Word by word, as a live transcript grows. Any mark on the way pauses input.
  const paused = words.some((_, i) => speech.marks(words.slice(0, i + 1).join(" ")) > 0);
  return {redirects: speech.redirects(text), result:speech.judge(words.join(" ")), paused};
})));
