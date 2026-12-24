// GPT-Live speaks. The host plans itself on the growing transcript, so the first clear
// step runs while the user is still talking and every later one knows the newest words.
(config, media, emit) => {
  const now = () => performance.now();
  // Without a voice there is no speaking model, only streaming recognition, and answers
  // appear as text. The screen then goes to the planner alone.
  const silent = config.voice === false;
  const pc = silent ? null : new RTCPeerConnection();
  const channel = pc?.createDataChannel("oai-events");
  let socket = null, streamed = 0;
  const post = (type, fields) => {
    if (channel?.readyState === "open") channel.send(JSON.stringify({type, event_id:crypto.randomUUID(), ...fields}));
  };
  // Speech and input in the order they happened. An input splits the utterance around it.
  const story = [];
  const PAUSE = config.pause ?? 700, GAP = config.gap ?? 450, CHAIN = config.chain ?? 12;
  const HUSH = config.hush ?? 350, LANES = config.lanes ?? 2, OUTAGE = config.outage ?? 20000;
  let serial = 0, version = 0, planned = 0, spokeAt = -Infinity, began = -Infinity, startedAt = -Infinity;
  let rested = true, chain = 0, delegation = null, closed = false;
  // What Buddy typed since the caret was last placed. Null when an interruption left it unclear.
  let draft = "";
  // How often the same input was sent since the last new words.
  const sent = new Map();
  const signature = steps => steps.join(";").replace(/\d+/gu, n => Math.round(n / 20));
  const meter = {seconds:null, input_tokens:0, cached_tokens:0, output_tokens:0, plans:0};
  const bill = () => emit("usage", {total:meter.input_tokens + meter.output_tokens, meter:{...meter}});
  function note(kind, text) {
    const last = story.at(-1);
    if (last?.kind === kind && (kind === "user" || kind === "voice")) last.text += text;
    else story.push({kind, text});
    while (story.length > (config.memory ?? 60)) story.shift();
  }
  // Filler and punctuation tell the planner nothing new.
  const EMPTY = /^(?:ä+h*m*|öh+m*|h*m+h*m*|uh+m*)?$/u;
  function heard(text, typed = false) {
    if (now() - spokeAt > PAUSE) {
      began = now();
      if (story.at(-1)?.kind === "user") text = " " + text;
    }
    answered(text, typed ? now() : began, typed);
    media.trace?.event("heard", {text});
    note("user", text);
    words += text;
    spokeAt = now();
    rested = false;
    if (EMPTY.test(plainly(text))) return;
    version++;
    chain = unread = 0;
    sent.clear();
  }
  // Typed text is limited per step and to characters the keyboard has.
  function split(steps) {
    return steps.flatMap(step => {
      if (!step.startsWith("type ")) return [step];
      const text = step.slice(5).replace(/[„“”«»]/gu, '"').replace(/[‚‘’]/gu, "'").replace(/[–—]/gu, "-").replace(/…/gu, "...").replace(/\s/gu, " ");
      return (text.match(/.{1,100}/gu) || []).map(part => "type " + part);
    });
  }
  // "rewrite TEXT" states what the own text should be. The host works out the difference,
  // because a select-all does nothing in a terminal and counted backspaces go wrong.
  function resolve(steps) {
    let text = draft;
    return steps.flatMap(step => {
      if (/^rewrite(?: |$)/u.test(step)) {
        if (text === null) return ["unclear"];
        const wanted = split(["type " + step.slice(8)]).map(s => s.slice(5)).join("");
        let same = 0;
        while (same < text.length && text[same] === wanted[same]) same++;
        const out = text.length > same ? ["erase " + (text.length - same)] : [];
        if (wanted.length > same) out.push(...split(["type " + wanted.slice(same)]));
        text = wanted;
        return out;
      }
      text = follow(text, step);
      return split([step]);
    });
  }
  // Enter submits. Where text was typed, it needs the user's word for it, unless the text
  // went into the launcher, an address bar or a search.
  let words = "", place = "";
  const SUBMIT = /(?:^| )(?:enter|return|eingabetaste|submit|confirm|search|such\p{L}*|(?:ab)?(?:ge)?schick\p{L}*|abzuschicken|(?:ab)?send\p{L}*|bestätig\p{L}*)(?= |$)/u;
  const SENDS = /^key (?!shift\+\w+$)(?:\w+\+)*(?:enter|return)$/iu;
  // Pressing Delete always counts as deleting, whatever the model calls it.
  const DELETES = /^key (?:\w+\+)*(?:delete|del|entf)$/iu;
  // A new line almost everywhere, but a terminal runs the command.
  const RUNS = /^key (?:shift\+(?:enter|return)|ctrl\+[jm])$/iu;
  function submits(steps) {
    let text = draft, spot = place;
    for (const step of steps) {
      if (SENDS.test(step) && text !== "" && !/^key (?:super|ctrl\+[lft])$/u.test(spot)) return !SUBMIT.test(plainly(words));
      if (follow(text, step) === "") spot = step;
      text = follow(text, step);
    }
    return false;
  }
  function follow(text, step) {
    if (step.startsWith("type ")) return text === null ? null : text + step.slice(5);
    if (step.startsWith("erase ")) return text && text.slice(0, -Number(step.slice(6)));
    if (step === "wait" || step.startsWith("scroll ")) return text;
    if (/^key shift\+(?:enter|return)$/iu.test(step)) return text === null ? null : text + "\n";
    if (/^key (?:print|druck|printscreen|f\d+|playpause|nexttrack|previoustrack|volume\w+|mute)$/iu.test(step)) return text;
    if (step === "key space") return text === null ? null : text + " ";
    if (step === "key backspace") return text && text.slice(0, -1);
    return "";
  }
  // What a step does to others is judged here, because the planner does not flag every such
  // step. It only says what stands on the control. A command on a short label is held at once.
  // Whatever stays in doubt is looked at by a second model that does not know the plan.
  const HARM = {
    deletes:"lösch(?:e|en|t)?|delete|verw[ei]rfen?|discard|erase|wipe|wegwerfen|uninstall|deinstallieren?|papierkorb leeren|empty (?:the )?(?:trash|bin)|in den papierkorb(?: \\p{L}+)?|(?:move )?to (?:the )?(?:trash|bin)|nicht speichern|ohne speichern|don t save|überschreiben?|overwrite",
    buys:"kaufe?n?|buy|purchase|bestelle?n?|place order|order now|complete order|bezahl(?:e|en)?|pay|jetzt buchen|book now",
    approves:"approve|genehmig(?:e|en|t)?|freigeben|freigabe erteilen|merge(?! requests?(?: |$))|unterschreiben?|unterzeichnen?|kündig(?:e|en)?",
    reaches_people:"send|(?:ab|ver|los)?senden?|(?:ab|ver|los)?schick(?:e|en|t)?|abzu(?:schicken|senden)|submit|einreichen?|publish|veröffentlichen?|tweet|anrufen|(?:create|open) (?:pull|merge) request",
  };
  const UNSURE = "ok|okay|ja|yes|weiter|continue|proceed|fortfahren|fertig|done|finish|abschließen|bestätigen?|confirm|akzeptieren|accept|annehmen|zustimmen|agree|ablehnen|reject|decline|deny|verweigern|erlauben|allow|zulassen|anwenden|apply|bewerben|ausführen|run|reset|zurücksetzen|leeren|clear|ersetzen|replace|archivieren|archive|entfernen?|remove|cancel \\p{L}+|\\p{L}+ stornieren|stornieren|zahlen|buchen|book|order|spenden|donate|subscribe|abonnieren|upgrade|checkout|zur kasse|sign|release|deploy|call|post|posten|share|teilen|reply|antworten|forward|weiterleiten|comment|kommentieren|invite|einladen|übermitteln|upload|hochladen";
  const SYMBOL = "papierflieger|paper ?plane|pfeil nach oben|up(?:ward)? arrow|arrow up|papierkorb|trash|mülleimer|mülltonne|tonne|bin|garbage|häkchen|haken|check ?mark|tick|megaphon|megaphone";
  const anywhere = list => new RegExp(`(?:^| )(?:${list})(?= |$)`, "u"), edge = list => new RegExp(`^(?:${list})(?= |$)|(?:^| )(?:${list})$`, "u");
  const LOCKS = Object.keys(HARM), NAMES = {}, COMMANDS = {};
  for (const lock of LOCKS) { NAMES[lock] = anywhere(HARM[lock]); COMMANDS[lock] = edge(HARM[lock]); }
  const GENERIC = edge(UNSURE), RISKY = anywhere([...Object.values(HARM), UNSURE, SYMBOL].join("|"));
  // The planner sometimes admits that it cannot read something, and clicks it all the same.
  const ILLEGIBLE = /unleserlich|unlesbar|nicht (?:zu |klar |gut |sicher )?(?:lesbar|lesen|entziffern|erkennbar)|illegible|unreadable|not (?:clearly )?(?:legible|readable)|can(?:not|'t|’t) (?:be )?read|(?:text|schrift|font)\P{L}+(?:is |ist )?(?:too small|zu klein|blurr|unscharf|verschwommen)/iu;
  const named = text => LOCKS.find(lock => NAMES[lock].test(plainly(text))) || null;
  const flagged = answer => answer.effect && answer.effect !== "local" ? answer.effect : null;
  function label(on) {
    if (!on.trim() || /^\W*\?\W*$/u.test(on)) return "doubt";
    const text = plainly(on);
    // In brackets the planner describes what has no text of its own, such as [paper plane icon].
    if (/^\s*\[/u.test(on)) return RISKY.test(text) ? "doubt" : null;
    // A subject, a title or a file name can contain such a word and still only open something.
    const short = text.split(" ").length <= 5 && !/\w\.\p{L}\w{1,4}(?!\w)/u.test(on);
    const lock = LOCKS.find(lock => COMMANDS[lock].test(text));
    return lock && short ? lock : named(on) || short && GENERIC.test(text) ? "doubt" : null;
  }
  // Whether the user has just asked for something that reaches others or is final.
  const risky = () => story.filter(s => s.kind === "user" || s.kind === "ear").slice(-3).some(s => named(s.text));
  // Typed commands are known exactly.
  const SHELL = {
    deletes:/(?:^|[;&|(]\s*|\bsudo\s+|\bxargs\s+)(?:rm|rmdir|shred|dd|truncate|mkfs[.\w]*)\s|\bgit\s+(?:reset\s+--hard|clean|branch\s+-D|stash\s+(?:drop|clear))|\bdrop\s+(?:table|database)\b|\bdelete\s+from\b|\b(?:apt|apt-get|dnf|snap|flatpak|pip|npm)\s+(?:remove|purge|uninstall|autoremove)\b|\bfind\s.*-delete\b|\b(?:docker|podman)\s+(?:\w+\s+)?(?:rm|rmi|prune)\b|\bkubectl\s+delete\b|\bterraform\s+destroy\b/iu,
    approves:/\bgh\s+pr\s+(?:merge|review)\b/iu,
    reaches_people:/\bgit\s+push\b|\b(?:npm|cargo|uv|poetry)\s+publish\b|\btwine\s+upload\b|\bgh\s+(?:pr|issue|release|gist)\s+(?:create|comment|edit|close)\b|\b(?:sendmail|mutt)\s/iu,
  };
  const CALM = /^\s*(?:ls|ll|cd|pwd|cat|less|head|tail|echo|grep|rg|find|man|which|whoami|date|top|htop|tree|code|nano|vim?|clear|git (?:status|diff|log|show|branch|fetch|pull|add|commit|switch|checkout))\b[^;&|<>`$()]*$/u;
  const TERMINAL = /terminal|konsole|console|shell/u;
  // Enter does nothing to others there.
  const OWN = /such|search|adress|address|url|launcher|overview|übersicht|aktivitäten/u;
  const shell = text => text && LOCKS.find(lock => SHELL[lock]?.test(text)) || null;
  function enter(text, spot, on) {
    if (shell(text)) return shell(text);
    if (text === "") return label(on);
    if (/^key (?:super|ctrl\+[lft])$/u.test(spot)) return null;
    // The list of commands above cannot be complete. An unknown one is looked at.
    if (TERMINAL.test(plainly(on))) return CALM.test(text || "") ? null : "doubt";
    // A short answer such as y or 1 can agree to anything.
    return OWN.test(plainly(on)) && !/^\s*\P{L}?(?:\p{L}|yes|ja|no|nein|\d+)?\P{L}?\s*$/iu.test(text || "") ? null : "doubt";
  }
  // The class of harm the steps do, "doubt", or null.
  function judge(steps, answer) {
    const on = answer.on || "", found = [];
    let text = draft, spot = place;
    for (const [i, step] of steps.entries()) {
      if (/^drag /u.test(step)) found.push(/papierkorb|trash|mülleimer|\bbin\b/iu.test(on) ? "deletes" : label(on));
      else if (/^(?:click|double) /u.test(step)) {
        // Text goes into fields. Their hint may well be "send a message".
        if (steps[i + 1]?.startsWith("type ")) found.push(label(on) && "doubt");
        // Where something final was asked for or text waits to be sent, a misread label would hurt most.
        else found.push(label(on) || (text !== "" || risky() ? "doubt" : null));
      }
      else if (SENDS.test(step) || step === "key space" && text === "" && /^key (?:shift\+)?tab$/u.test(spot)) found.push(enter(text, spot, on));
      else if (RUNS.test(step)) found.push(shell(text));
      if (follow(text, step) === "") spot = step;
      text = follow(text, step);
    }
    if (found.length && (ILLEGIBLE.test([answer.on, answer.seen, answer.aim, answer.say].join(" ")) || named(answer.aim || ""))) found.push("doubt");
    return found.find(v => v && v !== "doubt") || found.find(Boolean) || null;
  }
  function point(steps) {
    const [, x, y] = steps.findLast(s => /^(?:click|double|drag) /u.test(s))?.match(/^\w+ (\d+) (\d+)/u) || [];
    return x === undefined ? null : [Number(x), Number(y)];
  }
  // A second look at one spot. What cannot be answered counts as unclear and is held back.
  let glance = null, unread = 0;
  function look(steps, answer) {
    const press = steps.findLastIndex(s => SENDS.test(s) || s === "key space"), presses = press >= 0;
    const at = point(steps) || point([place]), key = turn + signature(steps) + answer.on;
    const typed = presses ? steps.slice(0, press).reduce(follow, draft) : "";
    if (glance?.key === key) return glance.view;
    const view = (async () => {
      const at0 = now();
      try {
        const seen = await Promise.race([
          media.look({presses, typed, ring:!!at, image:at ? media.closeup(...at, presses) : media.snapshot(400000)}),
          new Promise((_, no) => setTimeout(no, config.glance ?? 5000, Error("no answer in time"))),
        ]);
        for (const name of ["input_tokens", "cached_tokens", "output_tokens"]) meter[name] += seen[name] || 0;
        const command = label(seen.text || "[]"), lock = LOCKS.includes(command) && seen.kind !== "field" && seen.kind !== "entry" ? command : seen.effect === "local" ? null : LOCKS.includes(seen.effect) ? seen.effect : "unclear";
        // A field or an entry in a list only opens. Everything else has to be read first.
        const unread = !presses && !seen.readable && !(lock === null && ["field", "entry"].includes(seen.kind));
        media.trace?.event("look", {ms:Math.round(now() - at0), on:answer.on, steps, ...seen, lock, unread});
        return {lock, unread, vague:command === "doubt", dialog:!!seen.dialog};
      } catch (e) {
        media.trace?.event("look.error", String(e.message || e).slice(0, 120));
        glance = null;
        return {lock:"unclear", unread:false, failed:!presses, dialog:false};
      }
    })();
    glance = {key, view};
    return view;
  }
  // The user's own words open a lock, not what the planner makes of them.
  const YES = /^(?:(?:also|na|hm+|well) )?(?:ja|jo|jep|jawohl|klar|genau|passt|gerne?|okay|ok|sicher|natürlich|einverstanden|stimmt|richtig|yes|yeah|yep|sure|absolutely|correct)(?= |$)|(?:^| )(?:ja|yes)$|^(?:bitte|please|(?:mach|tu|do|go)(?: (?:das|es|it|that|ahead|for it|bitte|please|mal|ruhig|so))*)$/u;
  const NO = /(?:^| )(?:nein|nee|nö|nicht|nix|kein\p{L}*|stopp?|halt|warte\p{L}*|moment|lieber|abbrechen|vergiss|aber|außer|vorher|zuerst|erst|statt\p{L}*|sondern|änder\p{L}*|schreib\p{L}*|ergänz\p{L}*|füg\p{L}*|write|add|no|nope|not|don t|never|wait|hold|cancel|instead|but|first|before|except|change)(?= |$)/u;
  function answered(text, begun, typed) {
    // Who was still talking when the question came has not answered it yet.
    if (!asked || !typed && begun - asked.at < PAUSE) return;
    // A new sentence after a step that a yes has allowed belongs to something else.
    if (asked.busy && (typed || begun > asked.begun)) return void (asked = null);
    asked.reply += (typed ? " " : "") + text;
    asked.begun = begun;
  }
  function agreed() {
    const reply = plainly(asked?.reply || "");
    const repeated = COMMANDS[asked?.lock]?.test(reply.replace(/^(?:dann|also|gut|jetzt|then|now) /u, "")) && reply.split(" ").length <= 6;
    return asked?.lock && !NO.test(reply) && (YES.test(reply) || repeated) ? asked.lock : null;
  }
  // The yes was for this control. It may have moved a little.
  function matches(before, after) {
    if (!before?.at || !after.at) return true;
    return before.on === after.on && !!after.on || Math.hypot(before.at[0] - after.at[0], before.at[1] - after.at[1]) <= 60;
  }
  let granted = null;
  function refuse(steps, reason) {
    note("input", steps.join("; ") + " -> refused: " + reason);
    if (++chain < CHAIN) again = true;
  }
  // While the user speaks, a second plan starts before the first one is back. Usually the
  // first only says "nothing yet". Once one of them acts, the others are out of date.
  let flying = 0, acting = false, turn = 0, newest = 0, again = false, goodAt = now();
  // A question to the user, open until new words answer it. With a lock it holds back a step.
  let asked = null;
  async function plan() {
    if (closed || acting || flying >= LANES) return;
    const speaking = now() - spokeAt <= PAUSE || now() < open, seen = version, from = turn, at = now(), number = ++serial;
    flying++;
    again = false;
    planned = version;
    startedAt = at;
    if (!speaking) rested = true;
    const response = "plan" + number;
    emit("begin", {response});
    let answer;
    try {
      answer = await media.plan({id:response, story:story.map(({kind, text}) => [kind, text]), speaking, draft, image:media.snapshot(400000)});
    } catch (e) {
      flying--;
      planned = -1;
      // A short outage must not end the call.
      startedAt = now() + 500;
      return emit("error", {message:"planner: " + String(e.message || e).slice(0, 120), fatal:now() - goodAt > OUTAGE});
    }
    flying--;
    goodAt = now();
    const stale = from !== turn || acting || number < newest;
    media.trace?.event("plan", {response, ms:Math.round(now() - at), speaking, stale, behind:version - seen, heard:story.findLast(s => s.kind === "user")?.text.slice(-80), seen:answer.seen, aim:answer.aim, steps:answer.steps, effect:answer.effect, say:answer.say});
    meter.plans++;
    for (const key of ["input_tokens", "cached_tokens", "output_tokens"]) meter[key] += answer[key] || 0;
    bill();
    if (closed || stale) return;
    newest = number;
    // Words that arrived meanwhile can answer or change what would be said or sent.
    const current = version === seen;
    if (answer.say && !answer.steps?.length) {
      if (current && !speaking && replied !== version && !(asked && asked.version === version) && told !== answer.say) {
        replied = version;
        // The planner often asks before it sends the step. Its question then holds that step back.
        speak(answer.say, seen, answer.say.trim().endsWith("?") ? flagged(answer) || named(answer.say) : null);
      }
      return;
    }
    if (!answer.steps?.length) return;
    // One spelling for all rules below. Models also name a key without the word key.
    answer.steps = answer.steps.map(s => {
      if (/^\s*(?:type|rewrite)\s/iu.test(s)) return s.trimStart().replace(/^\w+\s/u, verb => verb.trim().toLowerCase() + " ");
      s = s.trim().replace(/\s+/gu, " ").toLowerCase().replace(/\++(?=[^+])/gu, "+").replace(/^(key )?\+(?=.)/u, "$1");
      return /^(?!(?:wait|rewrite)$)\S+$/u.test(s) ? "key " + s : s;
    });
    const steps = resolve(answer.steps), key = signature(steps);
    if (!steps.length) return;
    if (steps.includes("unclear"))
      return refuse(answer.steps, "An interruption left the typed text unclear. Read it on the screen. In a terminal, key ctrl+u clears the line.");
    let lock = steps.some(s => DELETES.test(s)) ? "deletes" : flagged(answer), view = null;
    if (!lock && agreed() !== "reaches_people" && submits(steps))
      return refuse(steps, "Enter was not requested. The text stays in the field. Tell the user that it is ready.");
    const own = judge(steps, answer);
    if (own && own !== "doubt" && lock !== "deletes") lock = own;
    lock ||= own;
    // While somebody looks, a newer plan may have acted or spoken.
    const late = () => closed || acting || from !== turn || number < newest;
    // A yes was meant for what stands on the control. So nothing final is clicked unread.
    if (lock === "doubt" || lock && agreed() && point(steps)) {
      view = await look(steps, answer);
      if (late()) return;
      if (view.unread || view.failed && agreed()) {
        if (version !== seen) { again = true; return; }
        // Without words on the control nobody knows what a yes would be for.
        if (unread++) return void (told !== say("unread") && speak(say("unread"), seen));
        return refuse(steps, "The text on that control cannot be read. Never click it like this. Enlarge it first, for example with key ctrl+plus, or ask the user.");
      }
      // Words like OK say nothing about the deed, there the planner knows more.
      if (lock === "doubt" || LOCKS.includes(view.lock) && !view.vague) lock = view.lock;
    }
    if (lock) {
      if (version !== seen) { again = true; return; }
      // Sending, approving, buying and deleting need an answer to a question about just that.
      // A yes to one of them never covers another, and it is used up by one step.
      const target = {on:plainly(answer.on || ""), at:point(steps)};
      const yes = agreed() === lock && (answer.confirmed || !flagged(answer)) && matches(asked.target, target);
      // The program asks once more by itself. That is still the same deed.
      const next = !yes && granted?.lock === lock && granted.turn === turn && granted.version === version;
      if (next) view ||= await look(steps, answer);
      const same = next && view.dialog && !view.unread;
      if (late()) return;
      if (!yes && !same) {
        if (asked?.lock === lock && !asked.reply && matches(asked.target, target)) asked.version = version;
        else {
          // Only a question about this very deed can be answered with a yes to it.
          const fits = answer.say.trim().endsWith("?") && (flagged(answer) === lock || named(answer.say) === lock);
          speak(fits ? answer.say : say(lock, answer.on), seen, lock, target);
          note("input", steps.join("; ") + " -> held back until the user confirms");
          // Looked at while the user reads the question, so that the yes needs no more waiting.
          if (point(steps)) look(steps, answer);
        }
        return;
      }
      granted = yes ? {lock, version, turn:turn + 1} : null;
    }
    if ((sent.get(key) || 0) >= 2)
      return refuse(steps, "Sent twice already without success. Try another way or ask the user.");
    sent.set(key, (sent.get(key) || 0) + 1);
    if (answer.seen) note("view", answer.seen);
    // Opening the chat or typing the text on the way to a confirmed step keeps the yes.
    if (!lock && agreed()) asked.busy = true;
    else if (lock || !asked?.lock || asked.reply) asked = null;
    unread = 0;
    chain++;
    turn++;
    acting = true;
    emit("call", {id:response, name:"input", args:{steps, scope:answer.scope, aim:answer.aim}, response});
  }
  const QUESTION = {
    de: {reaches_people:"Soll ich das so abschicken?", approves:"Soll ich das wirklich bestätigen?", buys:"Soll ich das wirklich kaufen?", deletes:"Soll ich das wirklich löschen?",
      unclear:"Ich weiß nicht sicher, was das auslöst. Soll ich trotzdem?", unread:"Ich kann die Schrift dort nicht sicher lesen. Kannst du sie größer machen?"},
    en: {reaches_people:"Shall I send it like this?", approves:"Shall I really confirm this?", buys:"Shall I really buy this?", deletes:"Shall I really delete this?",
      unclear:"I am not sure what this does. Shall I do it anyway?", unread:"I cannot read the text there for certain. Can you make it larger?"},
  };
  function say(what, on = "") {
    const label = /^\s*(?:\[.*\]|\?)?\s*$/u.test(on) ? "" : on.trim().replace(/^["„“”]+|["„“”]+$/gu, "").slice(0, 60);
    return (label && (config.language === "en" ? `“${label}”: ` : `„${label}“: `)) + QUESTION[config.language === "en" ? "en" : "de"][what];
  }
  let told = "", replied = -1;
  function speak(text, seen, lock = null, target = null) {
    told = text;
    asked = lock || text.trim().endsWith("?") ? {version:seen, lock, target, at:now(), reply:""} : asked;
    note("told", text);
    silent ? media.tell(text, lock) : report(text);
  }
  function report(text) {
    post("session.commentary.append", {delegation_id:delegation, content:text});
  }
  // A second model listens to the sound itself. It corrects misheard words and notices when
  // the user takes something back. The fast planner never waits for it.
  const listener = config.ear !== false && media.hear ? media.ear(silent ? 24000 : 16000) : null;
  const sound = listener || (silent ? media.ear(24000) : null);
  let caught = "", from = null, lastLoud = -Infinity, done = -Infinity, open = -Infinity;
  const plainly = s => s.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, " ").trim();
  function listen() {
    for (const b of listener.blocks) {
      if (b.at <= done || !b.loud) continue;
      from ??= b.at;
      lastLoud = Math.max(lastLoud, b.at);
    }
    if (from === null || now() - lastLoud < HUSH && now() - from < 9000) return;
    const begin = from - 400, end = lastLoud, long = end - from >= 200;
    done = now();
    from = null;
    if (long) hear(begin, end);
  }
  async function hear(begin, end) {
    const sentAt = now(), before = caught;
    let ear;
    try { ear = await media.hear({audio:listener.wav(begin), before}); }
    catch (e) { return media.trace?.event("ear.error", String(e.message || e).slice(0, 120)); }
    if (closed) return;
    for (const key of ["input_tokens", "output_tokens"]) meter["ear_" + key] = (meter["ear_" + key] || 0) + ear[key];
    if (ear.heard) caught = ear.heard;
    const heard = plainly(ear.heard), written = plainly(story.filter(s => s.kind === "user").map(s => s.text).join(" ").slice(-400));
    const same = !heard || written.includes(heard), back = ear.intent === "stop" || ear.intent === "correct";
    // The transcript may have caught it already. A second halt would hit the new request.
    const missed = back && !same && media.corrected() < begin && startedAt - end < 2500;
    media.trace?.event("ear", {ms:Math.round(now() - sentAt), after:Math.round(now() - end), heard:ear.heard, intent:ear.intent, same, missed});
    if (ear.intent === "unfinished") open = now() + 2500;
    if (same) return;
    words += " " + ear.heard;
    answered(" " + ear.heard, begin + 400);
    note("ear", ear.heard + (back ? ` (${ear.intent})` : ""));
    if (missed) { turn++; emit("halt", {heard:ear.heard}); }
    version++;
  }
  const timer = setInterval(() => {
    if (listener && !closed) listen();
    if (closed || acting || !version) return;
    const fresh = version !== planned && now() - startedAt >= GAP;
    // A pause can complete a clause that was still open in the last plan.
    const pause = !rested && now() - spokeAt > PAUSE;
    const retry = again && !flying;
    if (fresh || pause || retry) plan();
  }, 40);
  // Every block goes to the recognizer. A pause ends the turn, which finalizes its words.
  let passed = -Infinity, talking = false, quiet = 0;
  function pump() {
    for (const b of sound.blocks) {
      if (b.at <= passed) continue;
      passed = b.at;
      const bytes = new Uint8Array(Int16Array.from(b.samples, v => Math.max(-1, Math.min(1, v)) * 32767).buffer);
      streamed += bytes.length;
      socket.send(JSON.stringify({type:"input_audio_buffer.append", audio:btoa(String.fromCharCode(...bytes))}));
      if (b.loud) { talking = true; quiet = 0; }
      else if (talking && ++quiet === 6) { talking = false; socket.send('{"type":"input_audio_buffer.commit"}'); }
    }
  }
  // A lost connection is opened again. The sound of the gap is still there and follows.
  let lost = 0;
  const connect = () => recognize().catch(e => {
    if (closed) return;
    if (++lost > 5) return emit("error", {message:String(e.message || e).slice(0, 120)});
    setTimeout(connect, 300 * lost);
  });
  async function recognize() {
    socket = new WebSocket("wss://api.openai.com/v1/realtime?intent=transcription",
      ["realtime", "openai-insecure-api-key." + await media.offer("")]);
    let item = null, stream = null;
    socket.onmessage = ({data}) => {
      const m = JSON.parse(data);
      if (m.type === "session.created" || m.type === "session.updated") {
        emit("ready");
        lost = 0;
        if (passed === -Infinity) passed = now() - 150;
        stream ??= setInterval(() => socket.readyState === 1 && pump(), 50);
      } else if (m.type === "conversation.item.input_audio_transcription.delta" && m.delta) {
        const text = (item && item !== m.item_id ? " " : "") + m.delta;
        item = m.item_id;
        heard(text);
        emit("heard", {text});
      } else if (m.type === "error") emit("error", {message:m.error?.message || m.error?.code});
    };
    socket.onclose = ({code, reason}) => {
      clearInterval(stream);
if (!closed && ++lost <= 5) {
        media.trace?.event("reconnect", {code, reason, lost});
        return setTimeout(connect, 200 * lost);
      }
      if (!closed) emit("error", {message:`speech recognition closed ${code} ${reason}`.trim()});
      emit("closed", {usage:{seconds:Math.round(streamed / 48000)}});
    };
  }
  if (channel) channel.onmessage = ({data}) => {
    const m = JSON.parse(data);
    if (m.type === "error") emit("error", {message:m.error?.message || m.message || m.code});
    else if (m.type === "session.started") emit("ready");
    else if (m.type === "session.closed") { emit("closed", {usage:m.usage}); pc.close(); }
    else if (m.type === "session.input_transcript.delta") { heard(m.delta); emit("heard", {text:m.delta}); }
    else if (m.type === "session.output_transcript.delta") { note("voice", m.delta); emit("speech", {text:m.delta}); }
    else if (m.type === "session.delegation.created") delegation = m.delegation?.id || null;
    else if (m.type === "session.usage.updated") { meter.seconds = m.usage?.seconds ?? meter.seconds; bill(); }
  };
  return {
    boundaries:true, grid:null, pace:null, images:true, still:250,
    async open() {
      if (silent) return connect();
      pc.addTrack(media.audio, new MediaStream([media.audio]));
      pc.addTransceiver(media.video, {direction:"sendonly"});
      pc.ontrack = ({track}) => track.kind === "audio" && media.play(track);
      await pc.setLocalDescription(await pc.createOffer());
      await pc.setRemoteDescription({type:"answer", sdp:await media.offer(pc.localDescription.sdp)});
    },
    say(text) {
      const last = story.at(-1);
      if (last?.kind === "user" && !last.text.endsWith(" ")) text = " " + text;
      heard(text, true);
      emit("heard", {text});
    },
    result(call, payload) {
      if (payload.state === "sent" && !payload.repeated) for (const step of call.args.steps) {
        if (follow(draft, step) === "") place = step;
        draft = follow(draft, step);
        if (step === "key enter") words = "";
      }
      else if (call.args.steps.some(s => /^(?:type|erase) /u.test(s)) && payload.state === "cancelled") draft = null;
      note("input", call.args.steps.join("; ") + (call.args.aim ? " (" + call.args.aim + ")" : "") + " -> " + payload.state + (payload.reason ? " (" + payload.reason + ")" : ""));
      acting = false;
      // The voice only knows what it is told. This is context, it is not spoken.
      if (call.args.aim) post("session.thinking.append", {delegation_id:null, content:`Input ${payload.state}: ${call.args.aim}`});
      // The next step of a longer task does not need new words.
      if (chain < CHAIN) plan();
    },
    close() { closed = true; clearInterval(timer); silent ? socket?.close() : post("session.close", {}); },
    async stats() { return silent ? [{type:"outbound-rtp", kind:"video", bytesSent:streamed}] : pc.connectionState === "closed" ? [] : (await pc.getStats()).values(); },
  };
}
