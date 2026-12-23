// What the host itself recognizes in the user's words, for both live engines.
//
// A stop or correction word pauses input at once. Only the finished utterance decides
// what it was, because "Lass das" may still become "Lass das Fenster offen".
(() => {
  const plain = s => s.toLowerCase().replace(/['’]/gu, "").replace(/[^\p{L}\p{N}]+/gu, " ").trim();
  const STOP = String.raw`stopp?(?:e|en)?|abbrechen|abbruch|aufhören|halt(?: an)?|cancel|abort|quit it|` +
    String.raw`hör(?:e|t|en sie)?(?: (?:bitte|jetzt|sofort|endlich|damit|mal|doch))* auf|(?:lass|vergiss) (?:es|das)|` +
    String.raw`brich(?:t)?(?: (?:das|es|bitte|jetzt|sofort))* ab|never mind|forget (?:it|that)|das reicht|hände weg|thats enough|hands off|` +
    String.raw`mach(?:e)?(?: jetzt| bitte)* nichts(?: mehr)?|` +
    String.raw`(?:nicht|nichts) (?:mehr |weiter ?)*(?:machen|tun|klicken|anfassen)|(?:dont|do not) (?:do|touch|click) any(?:thing| more)`;
  const FIX = String.raw`nein|no|nope|(?:(?:ist|der|die|das) )*falsch(?:e|en|er|es)?|(?:doch )?nicht (?:löschen|mein(?:e|en|em|er)?|de[rnm]|die|das|diese[rnms]?)|` +
    String.raw`not (?:my|the|that|this)|sondern|stattdessen|statt|lieber|instead|rather|actually|(?:(?:is|the) )*wrong|dont|` +
    String.raw`moment|warte|wait|hold on|(?:ich )?meinte|i meant?`;
  // A named control or an existence statement, not an instruction to Buddy.
  const NAMED = /(?:^| )(?:der|den|dem|the|an?|einen?|knopf|button|taste|schaltfläche|key|auf|click|press|klick(?:e)?|drück(?:e)?|ist|sind|gibt|is|are|was|has|have|with|say|says|titled|called|named)$/u;
  const FILLER = new Set(("bitte jetzt sofort mal doch endlich alles damit das es dies ganz ok okay und and hey please right now " +
    "it this that von of off everything all immediately just moving clicking typing scrolling doing the mouse die maus den mauszeiger " +
    "pointer cursor there here hier warte wait moment nein no nicht weiter weitermachen machen nichts danke thanks thank you").split(" "));
  // Buddy says that something worked.
  const DONE = /(?:^| )(?:fertig|erledigt|geschafft|hab(?:e)? .{0,40}(?:geöffnet|gestartet|geklickt|geändert)|done|finished|completed|i(?: ha)?ve .{0,40}(?:opened|clicked|changed|started)|i (?:opened|clicked|changed|started)|is now (?:open|playing))(?= |$)/gu;
  const find = (words, source) => [...words.matchAll(new RegExp(`(?:^| )(?:${source})(?= |$)`, "gu"))]
    .filter(m => !NAMED.test(words.slice(0, m.index)));
  // A lone "Stop" is often transcribed as "Top". Pausing for a real "Top!" does no harm.
  const stops = words => /^top(?: top)*$/u.test(words) ? [words.match(/^.*$/u)] : find(words, STOP);
  const fixes = words => find(words, FIX);
  return {
    plain,
    claims: text => plain(text).match(DONE)?.length || 0,
    stops: words => stops(words).length,
    // Number of places so far that must pause input.
    marks: words => stops(words).length + fixes(words).length,
    // Words after the last correction or stop marker.
    tail(words) {
      const all = [...stops(words), ...fixes(words)].sort((a, b) => a.index + a[0].length - b.index - b[0].length);
      const last = all.at(-1);
      return last ? words.slice(last.index + last[0].length).trim().split(" ").filter(Boolean) : null;
    },
    // Enough of a new instruction to act on before the speaker pauses. A modal opening
    // ("du musst das Fenster ...") may still end in "nicht öffnen".
    clear: words => words.length > 2 && !words.some(w =>
      /^(?:nicht|kein\p{L}*|not|never|don|dont|musst|sollst|kannst|darfst|must|should|can|may)$/u.test(w)),
    // "No, not pink, click the blue one" names what is wrong and then the new step. Only a
    // clause that starts with the step itself counts, so "not click that" stays blocked.
    redirects: text => text.split(/[,;:.!?—–]+|\s-\s/u).map(plain).some(clause =>
      /^(?:(?:bitte|please|dann|then|sondern|but|und|and) )*(?:kli(?:ck|cke)|click|drück(?:e)?|press|nimm|take|use|wähl(?:e)?|choose|select|öffne|open|zeig(?:e)?|show|such(?:e)?|search|starte?|geh(?:e)?|go) \p{L}/u.test(clause) &&
      !/(?:^| )(?:nicht|nichts|kein\p{L}*|nie|niemals|not|never|dont|do not|no|nothing)(?= |$)/u.test(clause)),
    // The finished utterance: stop everything, change course, or nothing special.
    judge(words) {
      const stop = stops(words), every = new RegExp(`(?:^| )(?:${STOP})(?= |$)`, "gu");
      const only = m => words.slice(m.index + m[0].length).replace(every, " ").split(" ").every(w => !w || FILLER.has(w));
      if (stop.some(only)) return "stop";
      return stop.length || fixes(words).length ? "fix" : "none";
    },
  };
})()
