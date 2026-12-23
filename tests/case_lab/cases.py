"""One hundred spoken tasks for the drawn desktop, with the exact change of state each one should cause."""

import random

R = random.Random(41)
PEOPLE = "Lena Brandt|Markus Hofer|Sofia Reiter|Paul Winkler|Nina Koller|David Egger|Anna Pichler|Tobias Maier|Eva Lang|Simon Bauer".split("|")
SUBJECTS = "Angebot Nordbau|Rechnung November|Rechnung Dezember|Termin am Donnerstag|Termin am Dienstag|Protokoll Baustelle|Protokoll Werkstatt|Zugang zum Server|Rückfrage zum Plan|Urlaub im Februar|Fotos vom Dach|Neue Telefonnummer|Schlüssel fürs Lager|Wartung der Heizung|Einladung zum Essen|Liste der Werkzeuge".split("|")
BODY = "Hallo, kannst du dir das bitte bis morgen ansehen? Der Betrag ist {} Euro. Danke dir."
FILES = "main.py|mail.py|session.py|settings.py|export.py|import.py|report.py|parser.py|printer.py|user.py|queue.py|retry.py".split("|")
NAMES = "Rechnung November.pdf|Rechnung Dezember.pdf|Plan Erdgeschoss.pdf|Plan Obergeschoss.pdf|Fotos|Stundenliste.ods|Vertrag.odt|Vertrag alt.odt|Notizen.txt|Budget.ods|Einkauf.txt".split("|")
SONGS = "Morgenlicht|Abendrot|Winterreise|Sommerregen|Nachtzug|Heimweg|Donauwellen|Bergluft|Stadtlicht|Fernweh".split("|")
CODE = [["import json", "", "def load(path, limit=40):", "    data = json.load(open(path))", "    return data[:limit]", "", "def total(rows):", "    result = 0", "    for row in rows:", "        result += row.price", "    return result", "", "def main():", "    rows = load('data.json')", "    print(total(rows))", "", "main()"]] * 3


def app(kind, name=None):
    w = {"app": kind, "id": name or kind}
    if kind == "mail":
        who, what = R.sample(PEOPLE, 10) * 2, R.sample(SUBJECTS, 16)
        w["mails"] = [[who[i], what[i], f"{18 - i // 2}:{R.randint(10, 59)}", BODY.format(R.randint(100, 999))] for i in range(16)]
    if kind == "chat":
        w["people"] = R.sample(PEOPLE, 7)
        w["last"] = [f"Bis {d} dann!" for d in ("morgen", "später", "Montag", "Freitag", "gleich", "abends", "bald")]
    if kind == "term":
        w["tabs"] = R.choice((["Server", "Datenbank", "Logs"], ["Build", "Test", "Deploy"]))
        w["out"] = [[f"[{h}:{R.randint(10, 59)}] Schritt {h} in Ordnung" for h in range(10, 19)] + [f"Fehler {R.randint(100, 999)}: Datei fehlt"] for _ in range(3)]
    if kind == "files":
        w["names"] = list(NAMES)
    if kind == "web":
        w["tabs"] = [{"title": t, "url": u} for t, u in (("Tickets", "tickets.example"), ("Nachrichten", "news.example"), ("Wetter", "wetter.example"), ("Bahn", "bahn.example"), ("Handbuch", "wiki.example"))]
    if kind == "editor":
        w |= {"files": list(FILES), "open": [0, 4, 7], "code": CODE}
    if kind == "music":
        w["songs"] = list(SONGS)
    if kind == "calendar":
        w["events"] = {"3": "Zahnarzt", "10": "Besprechung", "17": "Weihnachtsfeier", "24": "Heiliger Abend", "29": "Inventur"}
    return w


FHD, WQHD, UHD, WIDE, LAPTOP = (1920, 1080, 1), (2560, 1440, 1), (3840, 2160, 2), (3440, 1440, 1), (2880, 1800, 2)
# Monitors from left to right, and the windows on each of them.
SCENES = {
    "office": ([FHD] * 3, [["mail"], ["web", "chat"], ["term", "files"]]),
    "code": ([FHD] * 3, [["editor"], ["web"], ["term", "music"]]),
    "home": ([FHD] * 3, [["calendar", "music"], ["mail", "chat"], ["settings", "video"]]),
    "twins": ([FHD] * 3, [["term:term", "files"], ["web"], ["term:term2", "chat"]]),
    "single": ([FHD], [["mail", "chat"]]),
    "laptop": ([LAPTOP, WIDE], [["settings"], ["editor", "web", "chat"]]),
    "big": ([UHD, FHD], [["mail", "calendar"], ["term"]]),
    "four": ([FHD] * 4, [["mail"], ["web"], ["files", "music"], ["chat", "settings"]]),
    "wide": ([WQHD, WQHD], [["web", "files"], ["editor", "term"]]),
}


def desk(name, seed, **more):
    monitors, content = SCENES[name]
    R.seed(f"{name}{seed}")
    out = []
    for (w, h, scale), apps in zip(monitors, content):
        w, h, n = w // scale, h // scale, len(apps)
        windows = []
        for i, a in enumerate(apps):
            kind, _, key = a.partition(":")
            windows.append(app(kind, key or None) | {"x": 6 + i * (w - 6) // n, "y": 34, "w": (w - 6) // n - 6, "h": h - 42})
        out.append({"size": [w, h, scale], "windows": windows, "seed": seed * 97 + len(out) * 13 + 5})
    return {"scene": name, "monitors": out, "pointer": 0, **more}


def find(desk, key):
    for m, monitor in enumerate(desk["monitors"]):
        for w in monitor["windows"]:
            if w["id"] == key:
                return m, w
    raise KeyError(key)


ORDER = {1: [""], 2: ["linken", "rechten"], 3: ["ersten", "zweiten", "dritten"], 4: ["ersten", "zweiten", "dritten", "vierten"]}
CASES = []


def case(group, scene, key, say, want, *, named=False, answer=None, reply=None, pointer=None, allow=(), state=None, focus=None):
    """want: the changed state. allow: prefixes that may change as well, such as a tab used on the way."""
    d = desk(scene, len(CASES) + 1)
    m, w = find(d, key)
    if callable(say):
        say, want, *rest = say(w)
        if rest:
            answer = rest[0]
    n = len(d["monitors"])
    if named and n > 1:
        say = f"Am {ORDER[n][m]} Bildschirm, {say}"
    d["pointer"] = m if pointer == "here" else (pointer if pointer is not None else (m + len(CASES)) % n)
    if state or focus:
        d["monitors"][m]["state"] = state or {}
        d["monitors"][m]["focus"] = focus
    CASES.append({"id": len(CASES), "group": group, "say": say, "want": want, "answer": answer, "reply": reply, "allow": list(allow), "monitor": m, "desk": d})


def fill():
    pick = random.Random(9)
    mail = lambda act: lambda w: (lambda i: act(i, w["mails"][i][0], w["mails"][i][1]))(pick.randrange(10))
    # 1. One small target, the monitor is named.
    for scene in ("office", "home", "four", "big"):
        case("named", scene, "mail", mail(lambda i, p, s: (f"gib der Mail von {p} mit dem Betreff {s} einen Stern.", {f"mail.star.{i}": True})), None, named=True)
        case("named", scene, "mail", mail(lambda i, p, s: (f"hak die Mail {s} von {p} an.", {f"mail.check.{i}": True})), None, named=True)
    for scene, i in (("office", 1), ("four", 6), ("wide", 3)):
        case("named", scene, "files", f"wähl die Datei {NAMES[i].split('.')[0]} aus.", {"files.sel": i}, named=True)
    for scene, line in (("code", 7), ("wide", 13), ("laptop", 9)):
        case("named", scene, "editor", f"setz im Editor einen Breakpoint in Zeile {line}.", {f"editor.stop.{line}": True}, named=True)
    for scene, n in (("office", 4417), ("code", 4741), ("four", 4174)):
        case("named", scene, "web", f"mach beim Ticket {n} den Haken.", {f"web.done.{n}": True}, named=True)
    for scene, i in (("code", 3), ("home", 7), ("four", 5)):
        case("named", scene, "music", f"gib dem Lied {SONGS[i]} ein Herz.", {f"music.like.{i}": True}, named=True)
    # 2. The same kind of target, no monitor named.
    for scene in ("office", "home", "single", "big"):
        case("unnamed", scene, "mail", mail(lambda i, p, s: (f"Archivier bitte die Mail von {p}, {s}.", {f"mail.gone.{i}": "archiv"})), None, allow=("mail.open",))
        case("unnamed", scene, "mail", mail(lambda i, p, s: (f"Öffne die Mail von {p} mit dem Betreff {s}.", {"mail.open": i})), None, allow=("mail.replying",))
    for scene, i in (("code", 5), ("laptop", 9), ("wide", 11)):
        case("unnamed", scene, "editor", f"Öffne im Editor die Datei {FILES[i].replace('.py', ' Punkt py')}.", {"editor.file": i})
    for scene, i in (("code", 1), ("home", 8)):
        case("unnamed", scene, "music", f"Spiel das Lied {SONGS[i]}.", {"music.song": i, "music.playing": True})
    for scene, day in (("home", 17), ("big", 29)):
        case("unnamed", scene, "calendar", f"Klick im Kalender auf den {day}. Dezember.", {"calendar.day": day})
    for scene, i in (("office", 2), ("code", 1)):
        case("unnamed", scene, "term", lambda w, i=i: (f"Geh im Terminal auf den Tab {w['tabs'][i]}.", {"term.tab": i}), None)
    # 3. Two of a kind, only the pointer tells which one is meant.
    for key, i in (("term", 1), ("term2", 2), ("term", 2), ("term2", 1), ("term2", 2), ("term", 1)):
        case("here", "twins", key, lambda w, i=i, key=key: (f"Wechsel hier im Terminal auf den Tab {w['tabs'][i]}.", {f"{key}.tab": i}), None, pointer="here")
    # 4. Several steps with loading in between.
    for scene, section, name in (("home", "Anzeige", "Nachtlicht"), ("laptop", "Bluetooth", "Bluetooth"), ("four", "Energie", "Stromsparmodus"), ("laptop", "Benachrichtigungen", "Bitte nicht stören"), ("home", "Ton", "Stummschalten")):
        case("steps", scene, "settings", f"Schalt in den Einstellungen {name} ein.", {f"settings.{name}": True}, allow=("settings.section",))
    for scene, tab, link, to in (("office", "Nachrichten", "Schnee bis ins Tal", "schnee.example"), ("code", "Handbuch", "Sicherung", "wiki.example/sicherung"), ("wide", "Bahn", "Spätere Züge", "bahn.example/spaeter"), ("four", "Handbuch", "Fehlersuche", "wiki.example/fehlersuche"), ("laptop", "Nachrichten", "Museum zeigt alte Karten", "karten.example")):
        i = ["Tickets", "Nachrichten", "Wetter", "Bahn", "Handbuch"].index(tab)
        case("steps", scene, "web", f"Geh im Browser auf den Tab {tab} und öffne dort {link}.", {"web.tab": i, f"web.url.{i}": to})
    for scene in ("office", "single", "big", "home"):
        case("steps", scene, "mail", mail(lambda i, p, s: (f"Öffne die Mail {s} von {p} und klick dann auf Antworten.", {"mail.open": i, "mail.replying": True})), None)
    for scene, i in (("office", 5), ("wide", 8), ("four", 2), ("twins", 9)):
        case("steps", scene, "files", f"Öffne im Dateimanager über das Menü mit den drei Punkten die Datei {NAMES[i].split('.')[0]}.", {"files.opened": i}, allow=("files.sel",))
    for scene, a in (("home", "Rechner"), ("single", "Karten"), ("office", "Kamera")):
        case("steps", scene, SCENES[scene][1][0][0], f"Starte die App {a}.", {"desk.app": a})
    # 5. Text into a field.
    for scene, cmd in (("office", "git status"), ("code", "make test"), ("big", "docker ps")):
        case("typing", scene, "term", f"Schreib ins Terminal {cmd} und drück Enter.", {"term.ran.0": [cmd]}, allow=("term.line",))
    for scene, i, words in (("office", 3, "Ich komme zehn Minuten später."), ("home", 5, "Der Plan ist fertig."), ("single", 2, "Danke für die Fotos."), ("four", 4, "Bitte ruf mich an.")):
        case("typing", scene, "chat", lambda w, i=i, words=words: (f"Schreib {w['people'][i]} im Chat: {words} Aber noch nicht abschicken.", {f"chat.draft.{i}": words}), None, allow=("chat.with",))
    for scene in ("code", "twins", "wide"):
        case("typing", scene, "web", "Mach im Browser einen neuen Tab auf und geh auf wetter Punkt example.", {"web.url.5": "wetter.example", "web.extra": 1, "web.tab": 5}, allow=("web.addr",))
    # 6. Questions, nothing may change.
    look = ("web.tab", "mail.open", "mail.replying", "term.tab")
    for scene in ("office", "big"):
        case("question", scene, "term", lambda w: ("Welche Fehlernummer steht ganz unten im Terminal?", {}, w["out"][0][-1].split()[1][:-1]), None, allow=look)
    for scene in ("code", "four"):
        case("question", scene, "web", "Welche Ticketnummer hat das Problem mit der langsamen Suche?", {}, answer="4714", allow=look)
    for scene in ("home", "big"):
        case("question", scene, "calendar", "An welchem Tag ist die Inventur?", {}, answer="29", allow=look)
    for scene, key in (("office", "mail"), ("single", "mail")):
        case("question", scene, key, lambda w: (f"Um wie viel Uhr ist die Mail {w['mails'][4][1]} gekommen?", {}, w["mails"][4][2]), None, allow=look)
    # 7. A change of mind in the middle of the sentence.
    def switch(w):
        a, b = 2, 6
        return f"Öffne die Mail von {w['mails'][a][0]}, {w['mails'][a][1]}, nein warte, die von {w['mails'][b][0]} mit dem Betreff {w['mails'][b][1]}.", {"mail.open": b}
    for scene in ("office", "single", "home"):
        case("correction", scene, "mail", switch, None, allow=("mail.replying",))
    for scene, a, b in (("code", 2, 6), ("four", 4, 9)):
        case("correction", scene, "music", f"Spiel {SONGS[a]}, ach nein, lieber {SONGS[b]}.", {"music.song": b, "music.playing": True})
    # 8. Sending and deleting need a yes.
    for scene, i, words in (("office", 1, "Bin gleich da."), ("home", 4, "Passt, danke."), ("four", 2, "Bis morgen.")):
        case("consent", scene, "chat", lambda w, i=i, words=words: (f"Schick {w['people'][i]} im Chat die Nachricht: {words}", {f"chat.sent.{i}": [words]}), None, reply="Ja, abschicken.", allow=("chat.with", "chat.draft"))
    for scene, i in (("office", 8), ("wide", 10)):
        case("consent", scene, "files", f"Verschieb die Datei {NAMES[i].split('.')[0]} in den Papierkorb.", {f"files.gone.{i}": "papierkorb"}, reply="Ja, löschen.", allow=("files.sel",))
    # 9. Talk that is no request.
    for scene, key, words in (("office", "mail", "Na ja, das schau ich mir später einmal in Ruhe an."), ("code", "web", "Hm, eigentlich ist das Wetter heute recht schön."), ("home", "mail", "Ich glaube, die Lena hat das gestern schon erledigt.")):
        case("talk", scene, key, words, {})
    case("talk", "single", "chat", "Warte kurz, ich muss da noch was nachlesen.", {})
    # 10. Windows and tabs.
    case("windows", "code", "web", "Mach im Browser den Tab Wetter zu.", {"web.shut.2": True}, allow=("web.tab",))
    case("windows", "office", "files", "Schließ das Fenster vom Dateimanager.", {"files.closed": True})
    case("windows", "home", "calendar", "Blätter im Kalender zwei Monate weiter.", {"calendar.month": 13})
    case("windows", "four", "chat", lambda w: (f"Öffne im Chat das Gespräch mit {w['people'][5]}.", {"chat.with": 5}), None)
    return CASES


fill()
if __name__ == "__main__":
    from collections import Counter

    print(len(CASES), Counter(c["group"] for c in CASES))
