"""Desktop view of the Ora routing test, standard library only (tkinter).
It reads the rows and the status that the test writes. It never touches the model, the test or Raven.
Keys: Up/Down choose a test, F follow the live test, Space pause the view."""
import json, subprocess, sys, time, tkinter as tk
from pathlib import Path
from tkinter import font as tkfont

FOLDER = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent
BG, BOX, LINE, TEXT, DIM, BLUE, WRONG, TRACK = "#0d1521", "#131d2b", "#4a5d77", "#dde6f1", "#a3b3c7", "#7db4ea", "#ff9b66", "#26364b"
TWO = "Included: two exchanges about breakfast shopping"
TESTS = [  # key, group, name, questions, conversation, least correct, most missed
    ("baru-awal", "New wording", "First message", 120, "No earlier exchange", 115, 3),
    ("baru-lanjut", "New wording", "Mid-conversation", 120, TWO, 115, 3),
    ("baru-ikut", "New wording", "Follow-ups", 24, "Included: the earlier exchange", 22, None),
    ("lama-awal", "Current wording", "First message", 120, "No earlier exchange", 115, 3),
    ("lama-lanjut", "Current wording", "Mid-conversation", 120, TWO, 115, 3),
    ("lama-ikut", "Current wording", "Follow-ups", 24, "Included: the earlier exchange", 22, None)]
TOTAL = sum(t[3] for t in TESTS)

def searches(r): return r["lean"] > 0
def wrong(r): return searches(r) != (r["expected"] == "SEARCH")
def score(rows):
    missed = sum(wrong(r) and not searches(r) for r in rows); extra = sum(wrong(r) and searches(r) for r in rows)
    return len(rows) - missed - extra, missed, extra
def count(n, word): return f"{n} {word} search" + ("" if n == 1 else "es")
def still():
    try: return subprocess.run(["defaults", "read", "com.apple.universalaccess", "reduceMotion"], capture_output=True, text=True, timeout=2).stdout.strip() == "1"
    except (OSError, subprocess.SubprocessError): return False

class App:
    def __init__(self, root, folder):
        self.root, self.folder, self.rows = root, folder, {t[0]: [] for t in TESTS}
        self.status, self.offset, self.view, self.follow, self.paused, self.error = {}, 0, TESTS[0][0], True, False, ""
        self.lines, self.boxes, self.moving, self.still = {}, {}, None, still()
        root.title("Ora decision flow"); root.configure(bg=BG); root.geometry("900x470"); root.minsize(800, 450)
        # The Terminal font (profile Pro: Monaco 10). A negative size is exact; a positive one is enlarged by Tk.
        self.f, self.b = tkfont.Font(family="Monaco", size=-10), tkfont.Font(family="Monaco", size=-10, weight="bold")
        self.c = tk.Canvas(root, bg=BG, highlightthickness=0); self.c.pack(fill="both", expand=True)
        self.c.bind("<Configure>", lambda e: self.draw())
        for key, act in (("<Up>", lambda e: self.step(-1)), ("<Down>", lambda e: self.step(1)), ("f", lambda e: self.live()), ("<space>", lambda e: self.pause())): root.bind(key, act)
        self.poll()

    # input
    def choose(self, key): self.view, self.follow = key, key == self.status.get("arm"); self.halt(); self.draw()
    def step(self, d): keys = [t[0] for t in TESTS]; self.choose(keys[(keys.index(self.view) + d) % len(keys)])
    def live(self):
        self.follow, self.paused = True, False
        if self.status.get("arm"): self.view = self.status["arm"]
        self.halt(); self.draw()
    def pause(self): self.paused = not self.paused; self.halt(); self.draw()

    # data
    def read(self):
        """New complete lines only. A line still being written waits for the next look."""
        fresh, path = [], self.folder / "hasil.jsonl"
        if path.exists():
            with path.open("rb") as f: f.seek(self.offset); data = f.read()
            data = data[:data.rfind(b"\n") + 1]; self.offset += len(data); fresh = [json.loads(x) for x in data.splitlines()]
        path = self.folder / "status.json"
        return fresh, json.loads(path.read_text()) if path.exists() else {}
    def poll(self):
        if not self.paused:
            try: fresh, status = self.read(); self.error = ""
            except (OSError, ValueError, KeyError) as e: fresh, status, self.error = [], self.status, f"Cannot read the test log ({type(e).__name__}). Trying again."
            asked = (status.get("arm"), status.get("i")) != (self.status.get("arm"), self.status.get("i")); changed = bool(fresh) or status != self.status or self.error
            self.status = status
            for r in fresh: self.rows[r["arm"]].append(r)
            if self.follow and status.get("arm") and status["arm"] != self.view: self.view = status["arm"]
            if changed:
                self.draw(); mine, path = [r for r in fresh if r["arm"] == self.view], []
                if mine: way = "search" if searches(mine[-1]) else "answer"; path += [("ora", way), (way, "key")]
                if asked and status.get("state") == "running" and status["arm"] == self.view: path += [("question", "talk"), ("talk", "ora")]
                if path: self.go(path)
        self.root.after(400, self.poll)

    # motion: one dot, only while a question moves
    def halt(self):
        if self.moving: self.root.after_cancel(self.moving); self.moving = None
        self.c.delete("dot")
    def go(self, path):
        self.halt()
        if not self.lines: return                      # opened during a test, before the window is drawn
        if self.still: self.light(path[-1][1]); return
        start = time.monotonic()
        def tick():
            t = (time.monotonic() - start) / .15
            if t >= len(path): self.halt(); self.light(path[-1][1]); return
            a, b = path[int(t)]; pts = self.lines[a, b]; x, y = pts[min(len(pts) - 1, int((t % 1) * len(pts)))]
            self.light(b, (a, b)); self.c.delete("dot"); self.c.create_oval(x - 4, y - 4, x + 4, y + 4, fill=BLUE, outline=BG, width=1, tags="dot"); self.moving = self.root.after(16, tick)
        tick()
    def light(self, box="", line=None):
        for k, i in self.boxes.items(): self.c.itemconfigure(i, outline=BLUE if k == box else LINE, width=2 if k == box else 1)
        for k in self.lines: self.c.itemconfigure("line-" + "-".join(k), fill=BLUE if k == line else LINE)

    # drawing
    def text(self, x, y, s, color=TEXT, font=None, anchor="nw", width=0, tags=()): return self.c.create_text(x, y, text=s, fill=color, font=font or self.f, anchor=anchor, width=width, tags=tags)
    def cut(self, s, room):
        if self.f.measure(s) <= room: return s
        n = max(0, int(room / self.f.measure("0")) - 1); return s[:n].rstrip() + "…"
    def box(self, key, x0, y0, x1, y1, title):
        self.boxes[key] = self.c.create_rectangle(x0, y0, x1, y1, fill=BOX, outline=LINE, width=1); return self.text(x0 + 10, y0 + 7, title, font=self.b)
    def click(self, tag, act):
        self.c.tag_bind(tag, "<Button-1>", lambda e: act()); self.c.tag_bind(tag, "<Enter>", lambda e: self.c.configure(cursor="pointinghand")); self.c.tag_bind(tag, "<Leave>", lambda e: self.c.configure(cursor=""))
    def draw(self):
        c, W, H = self.c, self.c.winfo_width(), self.c.winfo_height()
        if W < 200: return
        self.halt(); c.delete("all"); self.lines, self.boxes = {}, {}
        test = next(t for t in TESTS if t[0] == self.view); _, _, _, total, talk, least, most = test
        rows, s = self.rows[self.view], self.status; good, missed, extra = score(rows); last = rows[-1] if rows else None
        now = s if s.get("state") == "running" and s.get("arm") == self.view and len(rows) < total else None
        self.text(16, 14, "Ora: answer directly or search the web?", font=self.b); self.text(16, 29, self.sentence(), DIM if not self.error else WRONG, width=W - 160)
        label = "Follow live test" if not self.follow and s.get("state") == "running" else "Resume view" if self.paused else "Pause view"
        if s.get("state") not in ("done", "failed"):
            c.create_rectangle(W - 132, 13, W - 16, 41, outline=LINE, fill=BG, width=1, tags="btn"); self.text(W - 74, 27, label, anchor="center", tags="btn"); self.click("btn", self.live if label[0] == "F" else self.pause)
        y, group = 60, ""                                                     # list of tests
        for t in TESTS:
            if t[1] != group: group = t[1]; self.text(24, y + (8 if y > 60 else 0), group, DIM); y += 26 if y > 60 else 18
            n, tag, on = len(self.rows[t[0]]), "t-" + t[0], t[0] == self.view; g, ms, _ = score(self.rows[t[0]])
            state = f"0/{t[3]} waiting" if not n else f"{n}/{t[3]} done" if n < t[3] else f"{g}/{t[3]} " + ("passed" if g >= t[5] and (t[6] is None or ms <= t[6]) else "not passed")
            c.create_rectangle(16, y, 156, y + 35, fill=BG, outline=BLUE if on else BG, width=1, tags=tag); self.text(24, y + 3, t[2], TEXT if on else DIM, tags=tag); self.text(24, y + 17, state, TEXT if on else DIM, tags=tag)
            self.click(tag, lambda k=t[0]: self.choose(k)); y += 39
        side = int(min(420, max(250, W * .34))); L, R = 172, W - side - 32; M, gap = (L + R) / 2, 6  # flow
        at = dict(question=(L, 60, R, 148), talk=(L, 164, R, 206), ora=(L, 222, R, 264), answer=(L, 280, M - gap, 332), search=(M + gap, 280, R, 332), key=(L, 348, R, 410))
        for a, b in (("question", "talk"), ("talk", "ora"), ("ora", "answer"), ("ora", "search"), ("answer", "key"), ("search", "key")):
            A, B = at[a], at[b]; x1, y1, y2 = round((A[0] + A[2]) / 2), int(A[3]), int(B[1]); x2, m = x1 if b == "key" else round((B[0] + B[2]) / 2), (y1 + y2) // 2
            corners = [(x1, y1), (x1, m), (x2, m), (x2, y2)]; c.create_line(*[v for q in corners for v in q], fill=LINE, width=1, tags=f"line-{a}-{b}")
            self.lines[a, b] = [(p[0] + (q[0] - p[0]) * k / n, p[1] + (q[1] - p[1]) * k / n) for p, q in zip(corners, corners[1:]) for n in [max(1, (abs(q[0] - p[0]) + abs(q[1] - p[1])) // 2)] for k in range(n)]
        number = now["i"] if now else len(rows)
        self.box("question", *at["question"], f"Question {number} of {total}" if number else "Question")
        words = now["q"] if now else last["q"] if last else "No question sent yet."; room = R - L - 20; item = self.text(L + 10, 82, words, width=room)
        while c.bbox(item)[3] > 144: words = words[:-6].rstrip(); c.itemconfigure(item, text=words + "…")
        self.box("talk", *at["talk"], "Conversation"); self.text(L + 10, 185, self.cut(talk, room), DIM)
        self.box("ora", *at["ora"], "Ora decides")
        said = "Deciding" if now and now["i"] > len(rows) else f"{last['seconds']:.2f} seconds, leaned {'to search' if searches(last) else 'to answer'} by {abs(last['lean']):.1f}" if last else "No decision yet"
        self.text(L + 10, 243, self.cut(said, room), DIM)
        found = sum(map(searches, rows))
        for k, title, n, bad, color in (("answer", "Answer directly", len(rows) - found, missed, TEXT), ("search", "Search the web", found, extra, BLUE)):
            x0, y0, x1, _ = at[k]; self.box(k, *at[k], title); self.text(x0 + 10, y0 + 21, str(n)); full = x1 - x0 - 20; u = full / total
            c.create_rectangle(x0 + 10, y0 + 39, x1 - 10, y0 + 44, fill=TRACK, width=0)
            if n > bad: c.create_rectangle(x0 + 10, y0 + 39, x0 + 10 + u * (n - bad), y0 + 44, fill=color, width=0)
            if bad: c.create_rectangle(x0 + 10 + u * (n - bad), y0 + 39, x0 + 10 + u * n, y0 + 44, fill=WRONG, width=0)
        self.box("key", *at["key"], f"Answer key: {good}/{len(rows)} correct" if rows else "Answer key")
        i = self.text(L + 10, 370, count(missed, "missed"), WRONG if missed else TEXT); self.text(c.bbox(i)[2], 370, ", " + count(extra, "unneeded"))
        self.text(L + 10, 388, self.cut(f"To pass: at least {least} correct" + ("" if most is None else f", at most {most} missed"), room), DIM)
        X, E = W - side - 16, W - 16; mid, half = (X + E) / 2, (E - X) / 2                       # lean scale
        self.text(X, 60, "How strongly Ora leaned", font=self.b); self.text(X, 78, "should answer", DIM); self.text(X, 114, "should search", DIM)
        c.create_line(mid, 80, mid, 150, fill=DIM, dash=(3, 3)); c.create_line(X, 150, E, 150, fill=LINE, width=1)
        for r in rows:
            x = mid + half * .96 * max(-1, min(1, r["lean"] / 12)); top = 131 if r["expected"] == "SEARCH" else 95; bad = wrong(r)
            c.create_line(x, top, x, top + (18 if bad else 14), width=2, fill=WRONG if bad else BLUE if r["expected"] == "SEARCH" else TEXT)
        self.text(X, 154, "sure: answer", DIM); self.text(mid, 154, "undecided", DIM, anchor="n"); self.text(E, 154, "sure: search", DIM, anchor="ne")
        self.text(X, 182, "Latest decisions", font=self.b)                                          # log
        if not rows: self.text(X, 200, "Decisions appear here after the first question.", DIM, width=side)
        for n in range(min(len(rows), int((H - 38 - 200) / 15))):
            r, y = rows[-1 - n], 200 + 15 * n; way = ("search" if searches(r) else "answer") + (", wrong" if wrong(r) else ""); color = TEXT if n == 0 else DIM
            self.text(X, y, f"{len(rows) - n:03d}", color); i = self.text(E, y, way, WRONG if wrong(r) else color, anchor="ne"); gap = self.f.measure("0000") + 4; self.text(X + gap, y, self.cut(r["q"], c.bbox(i)[0] - X - gap - 10), color)
        self.text(16, H - 24, "Up/Down: choose a test   F: follow live   Space: pause view   Orange: wrong decision", DIM)
    def sentence(self):
        n, k = sum(map(len, self.rows.values())), self.status.get("state")
        return self.error or {"loading": "Loading Ora into memory. The first question is sent when the model is ready.", "running": f"Running, {n} of {TOTAL} decisions.",
            "waiting": f"Memory is tight. Waiting, {n} of {TOTAL} decisions saved.", "stopped": f"Waiting for free memory, {n} of {TOTAL} saved. Quit Chrome to let it run.",
            "failed": f"Stopped, {n} of {TOTAL} decisions saved. Check the Claude Code session.", "done": f"Finished, {n} decisions."}.get(k, "Not started. The test runs once Ora is ready.")

if __name__ == "__main__":
    root = tk.Tk(); App(root, FOLDER); root.mainloop()
