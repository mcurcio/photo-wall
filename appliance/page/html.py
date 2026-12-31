"""The Pi's own page drawn (decision 0055): one self-contained HTML document from a `PageView`. Pure. It
judges nothing. Every value is escaped here; the style and the script are constants, named by hash in the
Content-Security-Policy, so nothing else can run or load.

The colours are the console's tokens (central/console/src/design/tokens.css; held equal by
tests/node/page/test_page_words.py) and the marks its severity's (ui/severity.tsx). The script asks for
the page again every REFRESH_SECONDS while the tab is in view, writes each time in the reader's own zone,
and says so when the Pi stops answering. Without script the page reloads itself, with its times in UTC.
"""
from __future__ import annotations

import base64
import hashlib
from collections.abc import Mapping
from datetime import UTC, datetime
from html import escape
from types import MappingProxyType
from typing import Final

from appliance.page.view import At, Chip, FaultRow, Line, PageView, Section, Severity

REFRESH_SECONDS: Final = 10
_MARKS: Final = {Severity.OK: "●", Severity.NOTICE: "◆", Severity.ALARM: "▲", Severity.UNKNOWN: "○"}

DARK: Final[Mapping[str, str]] = MappingProxyType({
    "surface": "#0a0a0a", "text": "#dbdbdb", "muted": "#9ca3af", "line": "#262626",
    "ok": "#48ed98", "notice": "#ffd198", "alarm": "#f67d7d"})
LIGHT: Final[Mapping[str, str]] = MappingProxyType({
    "surface": "#ffffff", "text": "#3d3d3d", "muted": "#4b5563", "line": "#d4d4d4",
    "ok": "#07702a", "notice": "#805700", "alarm": "#b91c1c"})


def _colours(scheme: Mapping[str, str]) -> str:
    return "".join(f"--{name}:{value};" for name, value in scheme.items())


STYLE: Final = f"""
:root{{color-scheme:dark light;{_colours(DARK)}}}
@media (prefers-color-scheme:light){{:root{{{_colours(LIGHT)}}}}}
*{{box-sizing:border-box}}
body{{margin:0;background:var(--surface);color:var(--text);font:16px/1.5 system-ui,sans-serif;letter-spacing:.1px}}
main,footer{{max-width:44rem;margin:0 auto;padding:0 16px}}
main{{padding-top:32px}}
h1{{margin:0;font-size:28px;line-height:1.2;font-weight:600;text-wrap:balance}}
h2,h3{{margin:0;font-size:18px;line-height:1.3;font-weight:600}}
h3{{font-size:16px}}
p,ul{{margin:0}}
.about,.quiet,footer,time.none{{color:var(--muted);font-size:14px}}
.about{{margin-top:4px}}
.top{{margin:20px 0 32px}}
.top .chip{{font-size:18px;line-height:1.4;padding:8px 18px;gap:10px}}
section{{border-top:1px solid var(--line);padding:16px 0 24px}}
section section{{border-top:0;border-left:2px solid var(--line);padding:0 0 0 16px;margin-top:16px}}
.head{{display:flex;flex-wrap:wrap;align-items:center;gap:6px 10px;margin-bottom:8px}}
section section .head{{margin-bottom:4px}}
.name{{font-weight:500;overflow-wrap:anywhere}}
.says{{max-width:65ch;overflow-wrap:anywhere}}
.chip{{--tone:var(--muted);display:inline-flex;align-items:center;gap:6px;padding:2px 10px;font-size:13px;
border:1px solid var(--tone);border-radius:999px;background:color-mix(in srgb,var(--tone) 12%,transparent)}}
.chip i,li i{{color:var(--tone);font-style:normal}}
.ok{{--tone:var(--ok)}}.notice{{--tone:var(--notice)}}.alarm{{--tone:var(--alarm)}}.unknown{{--tone:var(--muted)}}
ul{{list-style:none;padding:0;margin-top:8px}}
li{{display:grid;grid-template-columns:1.25rem 1fr;gap:0 4px;padding:8px 0;border-top:1px solid var(--line)}}
li:first-child{{border-top:0}}
li span{{grid-column:2}}
time{{white-space:nowrap}}
footer{{padding-bottom:32px}}
#away{{position:sticky;top:0;padding:10px 16px;background:var(--surface);border-bottom:1px solid var(--alarm);text-align:center}}
#away[hidden]{{display:none}}
"""

SCRIPT: Final = f"""
"use strict";
const pad = {{hour: "2-digit", minute: "2-digit"}};
function words(at) {{
  const today = at.toDateString() === new Date().toDateString();
  return at.toLocaleString([], today ? pad : {{...pad, weekday: "short", day: "numeric", month: "short"}});
}}
function local(root) {{
  for (const time of root.querySelectorAll("time")) time.textContent = words(new Date(time.dateTime));
}}
const away = document.getElementById("away");
let last = document.querySelector("main").innerHTML, heard = new Date(), asking = false;
async function again() {{
  if (document.hidden || asking) return;
  asking = true;
  try {{
    const answer = await fetch("/", {{cache: "no-store", signal: AbortSignal.timeout(8000)}});
    if (!answer.ok) throw new Error(answer.status);
    const page = new DOMParser().parseFromString(await answer.text(), "text/html");
    const next = page.querySelector("main").innerHTML;
    heard = new Date();
    away.hidden = true;
    if (next !== last) {{
      last = next;
      local(page);
      document.title = page.title;
      document.querySelector("main").replaceWith(document.adoptNode(page.querySelector("main")));
    }}
  }} catch {{
    away.textContent = "This Pi stopped answering. What you see is from " + words(heard) + ".";
    away.hidden = false;
  }} finally {{
    asking = false;
  }}
}}
local(document);
document.getElementById("zone").textContent = "Times are in this browser's time zone.";
setInterval(again, {REFRESH_SECONDS * 1000});
document.addEventListener("visibilitychange", again);
"""


def _hash(text: str) -> str:
    return "'sha256-" + base64.b64encode(hashlib.sha256(text.encode()).digest()).decode() + "'"


CONTENT_SECURITY_POLICY: Final = (
    f"default-src 'none'; style-src {_hash(STYLE)}; script-src {_hash(SCRIPT)}; connect-src 'self'; img-src data:; "
    "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")


def page_html(view: PageView) -> bytes:
    """PURE. The whole document, UTF-8."""
    name = escape(view.name)
    about = "" if view.about is None else f'<p class="about">{escape(view.about)}</p>'
    clock = "" if view.clock_set else " The Pi's clock is not set, so its own times are left out."
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex">
<title>{escape(view.top.label)} · {name}</title>
<link rel="icon" href="data:,">
<noscript><meta http-equiv="refresh" content="{REFRESH_SECONDS * 3}"></noscript>
<style>{STYLE}</style>
</head>
<body>
<p id="away" role="alert" hidden></p>
<main>
<h1>{name}</h1>
{about}
<p class="top">{_chip(view.top)}</p>
{"".join(_section(section, 2) for section in view.sections)}
{_faults(view)}
</main>
<footer><p>This page is served by the Pi itself and only shows how it is.{clock} <span id="zone">Times are in UTC.</span></p></footer>
<script>{SCRIPT}</script>
</body>
</html>
""".encode()


def _section(section: Section, level: int) -> str:
    name = "" if section.name is None else f'<span class="name">{escape(section.name)}</span>'
    says = "".join(f'<p class="says">{_line(line)}</p>' for line in section.says)
    inside = "" if section.inside is None else _section(section.inside, level + 1)
    return (f'<section><div class="head"><h{level}>{escape(section.title)}</h{level}>{name}'
            f'{"".join(_chip(chip) for chip in section.chips)}</div>{says}{inside}</section>\n')


def _faults(view: PageView) -> str:
    if view.faults is None:
        return ""
    since: Line = ("Since the Pi's own message bus last started",) if view.faults_since is None \
        else ("Since ", view.faults_since)
    rows = "".join(_fault(row) for row in view.faults)
    body = f"<ul>{rows}</ul>" if rows else '<p class="says">None recorded.</p>'
    if view.faults_left_out:
        body += f'<p class="quiet">{view.faults_left_out} older not shown.</p>'
    return (f'<section><div class="head"><h2>Recent faults</h2><span class="quiet">{_line(since)}</span></div>'
            f"{body}</section>")


def _fault(row: FaultRow) -> str:
    return (f'<li class="{row.severity.value}"><i aria-hidden="true">{_MARKS[row.severity]}</i>'
            f'<span>{escape(row.what)}</span><span class="quiet">{_line(row.when)}</span></li>')


def _chip(chip: Chip) -> str:
    return (f'<span class="chip {chip.severity.value}"><i aria-hidden="true">{_MARKS[chip.severity]}</i>'
            f"{escape(chip.label)}</span>")


def _line(line: Line) -> str:
    return "".join(_time(part) if isinstance(part, At) else escape(part) for part in line)


def _time(at: At) -> str:
    moment = datetime.fromtimestamp(at.epoch, UTC)
    return f'<time datetime="{moment:%Y-%m-%dT%H:%M:%SZ}">{moment:%-d %b %H:%M} UTC</time>'


__all__ = ["CONTENT_SECURITY_POLICY", "DARK", "LIGHT", "REFRESH_SECONDS", "SCRIPT", "STYLE", "page_html"]
