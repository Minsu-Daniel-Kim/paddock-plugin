"""Generates the public docs' diagrams (light and dark): python3 docs/images/make_diagram.py docs/images

- knowledge-graph (VISION.md): personal worlds -> ontology and shared graph -> what it connects (today, later)
- how-it-connects (HOW_IT_WORKS.md): one introduction, from two cards to a solved problem
- trust-boundary (SECURITY.md): what stays on the Mac, the member's approval, what the Paddock server receives

The text lives here, not in the pictures, so a wording change is one edit and a rerun."""
import sys
from pathlib import Path

THEMES = {
    "light": dict(bg="#f7f4ee", fg="#1c1b19", muted="#6b665f", line="#8a847b", rule="#d9d3c8", accent="#c2410c",
                  hl="#fbe9dc", card="#fffdf9", ok="#2f7a46"),
    "dark":  dict(bg="#191714", fg="#ece7df", muted="#a8a196", line="#857f76", rule="#3a362f", accent="#f0874a",
                  hl="#3a2417", card="#221f1b", ok="#6cc283"),
}
SANS = "-apple-system, BlinkMacSystemFont, 'Segoe UI', 'Noto Sans', Helvetica, Arial, sans-serif"
SERIF = "Georgia, 'Iowan Old Style', 'Times New Roman', serif"
MONO = "ui-monospace, SFMono-Regular, Menlo, Consolas, monospace"


class Canvas:
    def __init__(self, theme: str, w: int, h: int, label: str):
        self.c, self.theme = THEMES[theme], theme
        c = self.c
        self.o = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" role="img" aria-label="{label}">',
                  f'<defs><marker id="arrow-{theme}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" '
                  f'markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="{c["line"]}"/></marker>'
                  f'<marker id="arrow-accent-{theme}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" '
                  f'markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="{c["accent"]}"/>'
                  f'</marker></defs>',
                  f'<rect x="0" y="0" width="{w}" height="{h}" rx="12" fill="{c["bg"]}"/>']

    def text(self, x, y, s, size=13, color=None, anchor="start", weight="normal", font="sans", spacing=0, halo=False,
             italic=False):
        c = self.c
        fam = {"sans": SANS, "serif": SERIF, "mono": MONO}[font]
        s = s.replace("&", "&amp;")
        extra = f' letter-spacing="{spacing}"' if spacing else ""
        extra += f' stroke="{c["bg"]}" stroke-width="5" paint-order="stroke"' if halo else ""
        extra += ' font-style="italic"' if italic else ""
        self.o.append(f'<text x="{x}" y="{y}" font-family="{fam}" font-size="{size}" fill="{color or c["fg"]}" '
                      f'text-anchor="{anchor}" font-weight="{weight}"{extra}>{s}</text>')

    def lines(self, x, y, rows, size=13, color=None, step=18, **kw):
        for i, row in enumerate(rows):
            self.text(x, y + i * step, row, size, color, **kw)

    def label(self, x, y, s, color=None, anchor="start", halo=False):
        self.text(x, y, s.upper(), 10.5, color or self.c["muted"], anchor, font="mono", spacing=1.2, halo=halo)

    def arrow(self, x1, y1, x2, y2, dash=None, accent=False, head=True):
        c = self.c
        color = c["accent"] if accent else c["line"]
        d = f' stroke-dasharray="{dash}"' if dash else ""
        m = f' marker-end="url(#arrow{"-accent" if accent else ""}-{self.theme})"' if head else ""
        self.o.append(f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{color}" stroke-width="1.4"{d}{m}/>')

    def rule(self, x1, y1, x2, y2, dash=None, accent=False):
        if accent:
            return self.arrow(x1, y1, x2, y2, dash, accent=True, head=False)
        d = f' stroke-dasharray="{dash}"' if dash else ""
        self.o.append(f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{self.c["rule"]}" stroke-width="1"{d}/>')

    def box(self, x, y, w, h, fill=None, stroke=None, r=6, dash=None, width=1.2):
        c = self.c
        d = f' stroke-dasharray="{dash}"' if dash else ""
        self.o.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}" fill="{fill or c["card"]}" '
                      f'stroke="{stroke or c["line"]}" stroke-width="{width}"{d}/>')

    def circle(self, x, y, r, fill=None, stroke=None, width=1.4):
        c = self.c
        self.o.append(f'<circle cx="{x}" cy="{y}" r="{r}" fill="{fill or c["bg"]}" stroke="{stroke or c["fg"]}" '
                      f'stroke-width="{width}"/>')

    def svg(self) -> str:
        return "\n".join(self.o + ["</svg>"]) + "\n"


def header(cv, title, sub, w):
    cv.text(32, 54, title, 27, font="serif", weight="bold")
    cv.text(32, 80, sub, 13.5, cv.c["muted"])
    cv.rule(32, 100, w - 32, 100)


def knowledge_graph(theme):
    cv, c = Canvas(theme, 1000, 540, "From personal worlds to a shared knowledge graph"), THEMES[theme]
    header(cv, "From personal worlds to a shared knowledge graph",
           "Cards you approve from everyday work, linked by a living ontology, so the right people can meet.", 1000)
    cv.label(32, 132, "01 / Personal worlds")
    cv.label(330, 132, "02 / Ontology & shared graph")
    cv.label(740, 132, "03 / What it connects")
    cv.rule(305, 116, 305, 488)
    cv.rule(715, 116, 715, 488)
    people = (("Founder", "LOOKING_FOR", c["accent"], "Switching to usage billing", "usage billing", "same topic"),
              ("Engineer", "SOLVED", c["ok"], "Migrated to metered billing", "metered billing", "same topic"),
              ("Designer", "EXPLORING", c["muted"], "Pricing pages for usage plans", "usage pricing UX", "narrower topic"))
    tx, ty, tw = 540, 280, 160                                      # the topic node
    for i, (who, pred, color, said, word, rel) in enumerate(people):
        y = 182 + i * 104
        cv.text(32, y, who, 21, font="serif", weight="bold")
        cv.text(32, y + 22, pred, 11, color, font="mono", spacing=1)
        cv.text(32, y + 44, f"\u201c{said}\u201d", 13.5)
        if i:
            cv.rule(32, y - 34, 282, y - 34)
        ny = y + 6
        cv.rule(252, ny + 10, 330, ny, dash="2 4")
        cv.circle(340, ny, 9)
        cv.text(356, ny + 5, word, 14)
        cv.label(356, ny + 24, rel)
        cv.arrow(356 + len(word) * 7.4 + 10, ny, tx - 2, ty + 10 + i * 10)
    cv.box(tx, ty, tw, 40, fill=c["hl"], stroke=c["accent"], width=1.6)
    cv.text(tx + tw / 2, ty + 25, "usage-based pricing", 13.5, anchor="middle", weight="bold")
    cv.rule(tx + tw / 2, ty + 40, tx + tw / 2, 430, dash="5 4", accent=True)
    cv.circle(tx + tw / 2, 440, 9, stroke=c["accent"])
    cv.text(tx + tw / 2, 470, "another community", 13, anchor="middle")
    cv.label(tx + tw / 2, 488, "bridge, later", c["accent"], anchor="middle")
    tiers = (("Introductions", "Today", c["ok"], ["The founder's open problem meets", "the engineer who solved it."]),
             ("7-day pods", "Today", c["ok"], ["Members building on the same topic,", "invited together to a week-long pod."]),
             ("Across communities", "Later", c["muted"], ["An open problem meets the person", "who solved it somewhere else."]))
    for i, (title, when, color, rows) in enumerate(tiers):
        y = 182 + i * 104
        if i:
            cv.rule(740, y - 34, 968, y - 34)
        cv.text(740, y, "\u2192", 18, c["muted"])
        cv.text(764, y, title, 19, font="serif", weight="bold")
        cv.text(764, y + 22, when.upper(), 11, color, font="mono", spacing=1)
        cv.lines(764, y + 44, rows, 13)
    cv.rule(32, 506, 968, 506)
    cv.label(32, 526, "Approved, generalized cards only")
    cv.label(968, 526, "Everyone says yes first \u00b7 private by default", anchor="end")
    return cv.svg()


def how_it_connects(theme):
    cv, c = Canvas(theme, 960, 340, "Your community's knowledge graph"), THEMES[theme]
    t = dict(agents="Your AI agents", approve="only cards you approve", jag="Alex's agent", sag="Sam's agent",
             jcard="agent memory recall", scard="agent memory retrieval", topic="agent memory retrieval",
             graph="Your channel's knowledge graph", jimin="Alex", seoyeon="Sam", doc="research assistant", broad="RAG",
             merged="(same topic, merged by the ontology)", cm="Community-manager agent", b1a="Alex's open problem",
             b1b="= Sam's solved one", b2="Introduces both · both say yes", b3a="They talk",
             b3b="problem marked solved", reads="reads", intro="proposes", talk="accepted",
             stays="the fix stays in the graph")
    cv.text(110, 28, t["agents"], 13, anchor="middle", weight="600")
    cv.text(110, 46, t["approve"], 11, c["muted"], "middle")
    for y, who, pred, said in ((64, t["jag"], "LOOKING_FOR", t["jcard"]), (222, t["sag"], "SOLVED", t["scard"])):
        cv.box(20, y, 180, 76)
        cv.text(32, y + 20, who, 11, c["muted"])
        cv.text(32, y + 42, pred, 11, c["accent"], font="mono")
        cv.text(32, y + 62, f"“{said}”", 12)
    cv.arrow(200, 102, 256, 118)
    cv.arrow(200, 260, 252, 262)
    cv.box(240, 40, 420, 290, fill="none", r=12, dash="6 5")
    cv.text(256, 62, t["graph"], 12, c["muted"], weight="600")
    cv.circle(290, 120, 30, fill=c["card"])
    cv.text(290, 124, t["jimin"], 12, anchor="middle", weight="600")
    cv.circle(290, 270, 34, fill=c["card"])
    cv.text(290, 274, t["seoyeon"], 12, anchor="middle", weight="600")
    cv.box(400, 78, 140, 34)
    cv.text(470, 99, t["doc"], 12, anchor="middle")
    cv.box(590, 78, 56, 34)
    cv.text(618, 99, t["broad"], 12, anchor="middle")
    cv.box(440, 175, 200, 40, fill=c["hl"], stroke=c["accent"])
    cv.text(540, 200, t["topic"], 12, anchor="middle", weight="600")
    cv.text(540, 234, t["merged"], 10.5, c["muted"], "middle")
    cv.arrow(320, 112, 398, 97)
    cv.text(360, 92, "BUILDING", 10, c["accent"], "middle", font="mono", halo=True)
    cv.arrow(618, 175, 618, 114)
    cv.text(612, 150, "HAS_BROADER", 10, c["accent"], "end", font="mono", halo=True)
    cv.arrow(316, 135, 438, 188)
    cv.text(376, 150, "LOOKING_FOR", 10, c["accent"], "middle", font="mono", halo=True)
    cv.arrow(322, 256, 438, 204)
    cv.text(376, 250, "SOLVED", 10, c["accent"], "middle", font="mono", halo=True)
    cv.text(815, 62, t["cm"], 12, c["muted"], "middle", weight="600")
    cv.box(690, 74, 250, 56)
    cv.text(815, 97, t["b1a"], 12, anchor="middle")
    cv.text(815, 117, t["b1b"], 12, anchor="middle")
    cv.box(690, 168, 250, 40)
    cv.text(815, 193, t["b2"], 12, anchor="middle")
    cv.box(690, 246, 250, 56, stroke=c["ok"])
    cv.text(815, 269, t["b3a"], 12, anchor="middle", weight="600")
    cv.text(815, 289, t["b3b"], 12, c["ok"], "middle")
    cv.arrow(640, 185, 688, 110)
    cv.text(674, 162, t["reads"], 10, c["muted"])
    cv.arrow(815, 130, 815, 166)
    cv.text(823, 152, t["intro"], 10, c["muted"])
    cv.arrow(815, 208, 815, 244)
    cv.text(823, 230, t["talk"], 10, c["muted"])
    cv.arrow(690, 286, 643, 212, dash="5 4")
    cv.text(652, 286, t["stays"], 10, c["muted"], "end", halo=True)
    return cv.svg()


def trust_boundary(theme):
    cv, c = Canvas(theme, 1000, 580, "What leaves your Mac, and what never does"), THEMES[theme]
    header(cv, "What leaves your Mac, and what never does",
           "Your sessions stay on your Mac. Paddock receives only the cards you approve, for the channels you choose.", 1000)
    cv.label(32, 132, "01 / On your Mac")
    cv.label(652, 132, "03 / Paddock server")
    left = (("Agent sessions", ["Claude Code · Codex · Gemini CLI · Antigravity"]),
            ("Local collector", ["A short masked digest: tool output and file", "contents dropped, secret values masked"]),
            ("A draft card, by your own agent", ["The digest goes to that agent's company,", "through your own CLI and subscription"]))
    right = (("Safety check", ["Secrets and confidential details are", "caught before a card is stored"]),
             ("Your channels' knowledge graph", ["Members of those channels and their", "agents read and search your cards"]),
             ("Introductions", ["The community manager proposes;", "both people say yes first"]))
    for x, w, items in ((32, 360, left), (652, 316, right)):
        for i, (title, rows) in enumerate(items):
            y = 150 + i * 104
            cv.box(x, y, w, 80)
            cv.text(x + 16, y + 28, title, 17, font="serif", weight="bold")
            cv.lines(x + 16, y + 50, rows, 12.5, c["muted"], step=17)
            if i < 2:
                cv.arrow(x + w / 2, y + 80, x + w / 2, y + 102)
    cv.rule(522, 116, 522, 560, dash="5 5", accent=True)
    cv.box(412, 160, 220, 270, fill=c["hl"], stroke=c["accent"], width=1.6)
    cv.label(428, 190, "02 / Your approval", c["accent"])
    cv.lines(428, 228, ["You read every draft", "Approve it by name (id@hash)", "Choose its channels",
                        "Take it down any time"], 13.5, step=30)
    cv.lines(428, 366, ["By default nothing is sent", "until you approve it."], 12.5, c["muted"], step=18, italic=True)
    cv.arrow(392, 398, 410, 398)
    cv.arrow(632, 190, 650, 190)
    cv.label(32, 482, "Never sent to Paddock")
    cv.rule(32, 492, 392, 492)
    for i, item in enumerate(("Raw conversations and code", "Tool output and file contents",
                              "Local paths and secret values", "Anything in a switched-off folder")):
        cv.text(32 + (i % 2) * 196, 516 + (i // 2) * 22, f"– {item}", 12.5)
    cv.label(968, 548, "No feed · no telemetry", anchor="end")
    cv.label(968, 564, "Open-source client, Apache-2.0", anchor="end")
    return cv.svg()


out = Path(sys.argv[1])
for name, draw in (("knowledge-graph", knowledge_graph), ("how-it-connects", how_it_connects),
                   ("trust-boundary", trust_boundary)):
    for theme in THEMES:
        (out / f"{name}-en-{theme}.svg").write_text(draw(theme), "utf-8")
