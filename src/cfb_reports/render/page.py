"""HTML shell.

Provides the page skeleton and theme CSS only. The narrative is written by the
model, which assembles it around these charts — code renders what benefits from
determinism, and prose is left to a writer.
"""

from __future__ import annotations

from collections.abc import Mapping

_CSS = """
:root { color-scheme: light dark; --fg: #16181d; --bg: #ffffff; --muted: #5b6470;
        --rule: #e3e6ea; --accent: #3b7dd8; }
@media (prefers-color-scheme: dark) {
  :root { --fg: #e8eaed; --bg: #14161a; --muted: #9aa4b2; --rule: #2a2e35; }
}
:root[data-theme="dark"] { --fg: #e8eaed; --bg: #14161a; --muted: #9aa4b2; --rule: #2a2e35; }
:root[data-theme="light"] { --fg: #16181d; --bg: #ffffff; --muted: #5b6470; --rule: #e3e6ea; }
body { margin: 0; padding: 2.5rem 1.25rem; background: var(--bg); color: var(--fg);
       font: 16px/1.65 ui-sans-serif, system-ui, -apple-system, sans-serif; }
main { max-width: 60rem; margin: 0 auto; }
h1 { font-size: 2rem; line-height: 1.2; margin: 0 0 .5rem; }
h2 { font-size: 1.25rem; margin: 2.5rem 0 .75rem; padding-bottom: .3rem;
     border-bottom: 1px solid var(--rule); }
figure { margin: 1.5rem 0; overflow-x: auto; }
figcaption { color: var(--muted); font-size: .875rem; margin-top: .5rem; }
table { border-collapse: collapse; width: 100%; font-size: .9375rem; }
th, td { text-align: left; padding: .5rem .75rem; border-bottom: 1px solid var(--rule); }
th { color: var(--muted); font-weight: 600; }
.note { border-left: 3px solid var(--accent);
        background: color-mix(in srgb, var(--accent) 8%, transparent);
        padding: .75rem 1rem; margin: 1rem 0; font-size: .9375rem; }
.wrap { overflow-x: auto; }
"""


def page_shell(title: str, body: str, *, charts: Mapping[str, str] | None = None) -> str:
    """Return page content for the Artifact tool.

    Emits no doctype, html, head, or body tags — the Artifact publisher wraps
    the content in its own skeleton.
    """
    rendered = "".join(
        f'<figure id="chart-{name}">{svg}</figure>' for name, svg in (charts or {}).items()
    )
    return f"<style>{_CSS}</style><main><h1>{title}</h1>{body}{rendered}</main>"
