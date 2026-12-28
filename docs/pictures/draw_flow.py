"""Draws the flow diagram of the readme, light and dark."""

import sys
from pathlib import Path

OUT = Path(sys.argv[1])
MID, RAIL, SIDE = 440, 145, 735  # the spine, the way back to build, the column of the person
W, H, BOX, PILL, TALL = 880, 966, 260, 210, 56
THEMES = {
    "light": dict(ink="#1f2328", soft="#59636e", line="#6e7781", panel="#f6f8fa", edge="#d1d9e0", box="#ffffff", you="#ddf4ff", ring="#0969da", back="#bc4c00"),
    "dark": dict(ink="#f0f6fc", soft="#9198a1", line="#8b949e", panel="#151b23", edge="#3d444d", box="#212830", you="#0c2d6b", ring="#4493f8", back="#f0883e"),
}
STEPS = {"tasks": (134, "an agent plans it"), "build": (346, "a fresh agent builds it"), "qa": (452, "your tests run"), "open-pr": (558, "a draft pull request"), "ai-review": (664, "another agent reviews it"), "ci": (770, "the checks on GitHub pass")}


def draw(c):
    out = []

    def words(x, y, text, size=15, fill="ink", weight=400, anchor="middle"):
        out.append(f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{weight}" fill="{c[fill]}" text-anchor="{anchor}">{text}</text>')

    def box(x, y, name, text, you=False):
        wide = PILL if you and x == SIDE else BOX
        out.append(f'<rect x="{x - wide / 2}" y="{y}" width="{wide}" height="{TALL}" rx="{TALL / 2 if you else 8}" fill="{c["you" if you else "box"]}" stroke="{c["ring" if you else "line"]}" stroke-width="{2.5 if you else 1.5}"/>')
        words(x, y + 24, name, weight=600)
        words(x, y + 43, text, 14, "ink" if you else "soft")

    def path(d, kind="line", ends="url(#line)", start="", dash=""):
        out.append(f'<path d="{d}" fill="none" stroke="{c[kind]}" stroke-width="1.75"' + (f' marker-end="{ends}"' if ends else "") + (f' marker-start="{start}"' if start else "") + (f' stroke-dasharray="{dash}"' if dash else "") + "/>")

    out.append(f'<rect x="25" y="104" width="830" height="752" rx="14" fill="{c["panel"]}" stroke="{c["edge"]}" stroke-width="1.5"/>')
    words(47, 134, "Workshop", 15, "soft", 600, "start")

    y = {name: at for name, (at, _) in STEPS.items()}
    path(f"M{MID} 72 V{y['tasks'] - 3}")
    path(f"M{MID} {y['tasks'] + TALL} V{y['build'] - 3}")
    words(MID - 12, 272, "most work items", 14, "soft", anchor="end")
    path(f"M{MID + BOX / 2} {y['tasks'] + 28} H{SIDE - 12} Q{SIDE} {y['tasks'] + 28} {SIDE} {y['tasks'] + 40} V237")
    words((MID + BOX / 2 + SIDE) / 2, y["tasks"] + 18, "bigger, high-risk ones", 14, "soft")
    path(f"M{SIDE} 296 V{y['build'] + 16} Q{SIDE} {y['build'] + 28} {SIDE - 12} {y['build'] + 28} H{MID + BOX / 2 + 3}")
    for one, two, said in (("build", "qa", ""), ("qa", "open-pr", "pass"), ("open-pr", "ai-review", ""), ("ai-review", "ci", "pass")):
        path(f"M{MID} {y[one] + TALL} V{y[two] - 3}")
        if said:
            words(MID + 12, y[two] - 20, said, 14, "soft", anchor="start")
    path(f"M{MID} {y['ci'] + TALL} V887")
    words(MID + 12, 846, "pass", 14, "soft", anchor="start")

    left = MID - BOX / 2
    path(f"M{left} 918 H{RAIL + 12} Q{RAIL} 918 {RAIL} 906 V{y['build'] + 40} Q{RAIL} {y['build'] + 28} {RAIL + 12} {y['build'] + 28} H{left - 3}", "back", "url(#back)")
    words((left + RAIL) / 2 + 4, 908, "a change", 14, "back")
    for name, said in (("qa", "fail"), ("ai-review", "a fault"), ("ci", "fail")):
        path(f"M{left} {y[name] + 28} H{RAIL}", "back", "")
        out.append(f'<circle cx="{RAIL}" cy="{y[name] + 28}" r="3.5" fill="{c["back"]}"/>')
        words((left + RAIL) / 2 + 4, y[name] + 18, said, 14, "back")

    edge, top, low, at = MID + BOX / 2 + 14, y["qa"], y["ci"] + TALL, (y["qa"] + y["ci"] + TALL) / 2
    path(f"M{edge} {top} q10 0 10 10 V{low - 10} q0 10 -10 10", ends="", dash="4 4")
    path(f"M{edge + 14} {at} H{SIDE - PILL / 2 - 4}", start="url(#line)", dash="4 4")
    words(SIDE, at - TALL / 2 - 14, "at any step", 14, "soft")

    box(MID, 16, "You pick a work item", "from your list", True)
    for name, (top, text) in STEPS.items():
        box(MID, top, name, text)
    box(SIDE, 240, "approve", "you say yes to the plan", True)
    box(SIDE, at - TALL / 2, "Workshop is stuck", "you answer", True)
    box(MID, 890, "You merge it", "or say what to change", True)

    heads = "".join(f'<marker id="{name}" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0 0 L10 5 L0 10 z" fill="{c[name]}"/></marker>' for name in ("line", "back"))
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" font-family="-apple-system, BlinkMacSystemFont, \'Segoe UI\', \'Noto Sans\', Helvetica, Arial, sans-serif"><title>How a work item goes through workshop</title><defs>{heads}</defs>\n' + "\n".join(out) + "\n</svg>\n"


for theme, colours in THEMES.items():
    (OUT / f"flow-{theme}.svg").write_text(draw(colours), encoding="utf-8")
