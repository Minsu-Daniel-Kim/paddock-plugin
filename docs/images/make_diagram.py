"""Generates the README diagram (en/ko x light/dark): python3 docs/images/make_diagram.py docs/images"""
import sys
from pathlib import Path

THEMES = {
    "light": dict(fg="#1f2328", muted="#59636e", line="#818b98", accent="#0969da", hl="#ddf4ff", card="#f6f8fa", bg="#ffffff", ok="#1a7f37"),
    "dark":  dict(fg="#e6edf3", muted="#9198a1", line="#6e7681", accent="#4493f8", hl="#0c2d6b", card="#151b23", bg="#0d1117", ok="#3fb950"),
}
L = {
 "en": dict(agents="Your AI agents", approve="only cards you approve", jag="Jimin's agent", sag="Seoyeon's agent",
            topic="Korean retrieval quality", graph="Your community's knowledge graph", jimin="Jimin", seoyeon="Seoyeon",
            doc="internal doc search", merged="(same topic, merged)", cm="Community-manager agent",
            b1a="Jimin's open problem", b1b="= Seoyeon's solved one", b2="Introduces both · both say yes",
            b3a="They talk", b3b="problem marked solved", reads="reads", intro="proposes", talk="accepted",
            stays="the fix stays in the graph", upload="upload"),
 "ko": dict(agents="각자의 AI 에이전트", approve="승인한 카드만", jag="지민의 에이전트", sag="서연의 에이전트",
            topic="한국어 검색 품질", graph="커뮤니티의 knowledge graph", jimin="지민", seoyeon="서연",
            doc="사내 문서 검색", merged="(같은 주제로 합쳐짐)", cm="커뮤니티 매니저 에이전트",
            b1a="지민의 막힌 문제", b1b="= 서연이 이미 푼 문제", b2="두 사람에게 소개 · 둘 다 수락",
            b3a="대화", b3b="문제가 '해결'로 바뀜", reads="읽음", intro="소개", talk="수락",
            stays="해법이 그래프에 남음", upload="업로드"),
}
SANS = "-apple-system, BlinkMacSystemFont, 'Segoe UI', 'Noto Sans', 'Apple SD Gothic Neo', 'Noto Sans KR', 'Malgun Gothic', Helvetica, Arial, sans-serif"
MONO = "ui-monospace, SFMono-Regular, Menlo, Consolas, monospace"

def svg(lang, theme):
    c, t = THEMES[theme], L[lang]
    def text(x, y, s, size=12, color=c["fg"], anchor="middle", weight="normal", mono=False, halo=False):
        fam = MONO if mono else SANS
        h = f' stroke="{c["bg"]}" stroke-width="4" paint-order="stroke"' if halo else ""
        return f'<text x="{x}" y="{y}" font-family="{fam}" font-size="{size}" fill="{color}" text-anchor="{anchor}" font-weight="{weight}"{h}>{s}</text>'
    def line(x1, y1, x2, y2, dash=False, color=None):
        d = ' stroke-dasharray="5 4"' if dash else ""
        return f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{color or c["line"]}" stroke-width="1.5"{d} marker-end="url(#arrow-{theme})"/>'
    def rect(x, y, w, h, fill, stroke=None, r=8, dash=False):
        d = ' stroke-dasharray="6 5"' if dash else ""
        return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}" fill="{fill}" stroke="{stroke or c["line"]}" stroke-width="1.2"{d}/>'
    o = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 960 340" role="img" aria-label="{t["graph"]}">',
         f'<defs><marker id="arrow-{theme}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
         f'<path d="M0,0 L10,5 L0,10 z" fill="{c["line"]}"/></marker></defs>']
    # column 1: agents and cards
    o += [text(110, 28, t["agents"], 13, weight="600"), text(110, 46, t["approve"], 11, c["muted"])]
    for y, who, pred in ((64, t["jag"], "LOOKING_FOR"), (222, t["sag"], "SOLVED")):
        o += [rect(20, y, 180, 76, c["card"]), text(32, y + 20, who, 11, c["muted"], "start"),
              text(32, y + 42, pred, 11, c["accent"], "start", mono=True), text(32, y + 62, t["topic"], 12, anchor="start")]
    o += [line(200, 102, 256, 118), line(200, 260, 252, 262)]
    # column 2: graph panel
    o += [rect(240, 40, 420, 290, "none", r=12, dash=True), text(256, 62, t["graph"], 12, c["muted"], "start", "600")]
    o += [f'<circle cx="290" cy="120" r="30" fill="{c["card"]}" stroke="{c["fg"]}" stroke-width="1.2"/>', text(290, 124, t["jimin"], 12, weight="600"),
          f'<circle cx="290" cy="270" r="34" fill="{c["card"]}" stroke="{c["fg"]}" stroke-width="1.2"/>', text(290, 274, t["seoyeon"], 12, weight="600")]
    o += [rect(400, 78, 140, 34, c["card"]), text(470, 99, t["doc"], 12),
          rect(590, 78, 56, 34, c["card"]), text(618, 99, "RAG", 12),
          rect(440, 175, 200, 40, c["hl"], c["accent"]), text(540, 200, t["topic"], 12, weight="600"),
          text(540, 234, t["merged"], 11, c["muted"])]
    o += [line(320, 112, 398, 97), text(360, 92, "BUILDING", 10, c["accent"], mono=True, halo=True),
          line(540, 95, 588, 95), text(564, 88, "USES", 10, c["accent"], mono=True, halo=True),
          line(316, 135, 438, 188), text(376, 150, "LOOKING_FOR", 10, c["accent"], mono=True, halo=True),
          line(322, 256, 438, 204), text(376, 250, "SOLVED", 10, c["accent"], mono=True, halo=True)]
    # column 3: community manager
    o += [text(815, 62, t["cm"], 12, c["muted"], weight="600")]
    o += [rect(690, 74, 250, 56, c["card"]), text(815, 97, t["b1a"], 12), text(815, 117, t["b1b"], 12),
          rect(690, 168, 250, 40, c["card"]), text(815, 193, t["b2"], 12),
          rect(690, 246, 250, 56, c["card"], c["ok"]), text(815, 269, t["b3a"], 12, weight="600"), text(815, 289, t["b3b"], 12, c["ok"])]
    o += [line(640, 185, 688, 110), text(662, 140, t["reads"], 10, c["muted"], halo=True),
          line(815, 130, 815, 166), text(823, 152, t["intro"], 10, c["muted"], "start"),
          line(815, 208, 815, 244), text(823, 230, t["talk"], 10, c["muted"], "start"),
          line(690, 286, 600, 217, dash=True), text(560, 300, t["stays"], 10, c["muted"], halo=True)]
    o.append("</svg>")
    return "\n".join(o) + "\n"

out = Path(sys.argv[1])
for lang in L:
    for theme in THEMES:
        (out / f"how-it-connects-{lang}-{theme}.svg").write_text(svg(lang, theme), "utf-8")
