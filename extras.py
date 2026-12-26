"""Audience-site renderers for build.py (Phases 1.5, 2, 3).

Data in:
  data/chapters/<slug>.json  timestamped chapters, guest, mentions, quotes
  articles/<slug>.md         front matter + HTML body (Recaps, Insider Takes, Debriefs, Essays)
  data/tools.json            tools mentioned on the show, from the Episode Insights DB
  data/lessons.json          episode role tags for search (the public lesson cards are retired)
  data/skills.json           free AI skill cards (files live in skills/<slug>/SKILL.md)
  data/reviews.json          Apple Podcasts reviews cache (refreshed online)
  stories/<slug>.md          listener-submitted field stories (moderated)
  data/translator.json       lines for the jobsite translator

Pages out:
  site/articles.html, site/articles/<slug>.html
  site/tools.html, site/assets/tools.csv
  site/lessons.html          the free AI skills library
  site/skills/<slug>.md      plain-text skill file
  site/skills/<slug>.zip     Claude upload (folder <slug>/SKILL.md)
  site/404.html              old lesson-deck addresses land on the library
  site/reviews.html
  site/join.html, site/stories.html, site/field-read.html, site/field-memory.html
  site/translator.html       standalone jobsite translator, not in the top nav
Plus per-episode blocks injected into episode pages.
"""

import csv
import hashlib
import html
import io
import json
import re
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).parent
SITE = ROOT / "site"
SUBSTACK = "https://constructionbriefs.substack.com"
APPLE_ID = "1746691812"
APPLE_REVIEWS = f"https://itunes.apple.com/us/rss/customerreviews/id={APPLE_ID}/sortBy=mostRecent/json"
APPLE_RATE = f"https://podcasts.apple.com/us/podcast/construction-conversations/id{APPLE_ID}?see-all=reviews"


def nodash(s: str) -> str:
    return (s or "").replace(" — ", ", ").replace("—", ", ").replace(" – ", ", ").replace("–", ", ")


def esc(s: str) -> str:
    return html.escape(nodash(s or ""))


# ---------------------------------------------------------------------------
# Single-sourced nav + footer (applied to every generated page)

# Top nav, in order. Field Memory keeps the NEW tag. Free AI Skills is the CTA.
NAV_ITEMS = [
    ("episodes.html", "Episodes"),
    ("articles.html", "Articles"),
    ("field-memory.html", "Field Memory"),
    ("join.html", "Join In"),
]
NAV_CTA = ("lessons.html", "Free AI Skills")

# (group label, links). Each link is (href, text, plausible event or "").
FOOT_ITEMS = [
    ("Listen", [
        ("https://podcasts.apple.com/us/podcast/construction-conversations/id1746691812", "Apple", "Platform: Apple"),
        ("https://open.spotify.com/show/3TPc3EDgxGvmJoRwmffVL3", "Spotify", "Platform: Spotify"),
        ("https://www.youtube.com/@ConstructionConversations", "YouTube", "Platform: YouTube"),
    ]),
    ("Follow", [
        ("https://www.linkedin.com/company/construction-conversations/", "LinkedIn", ""),
        ("https://www.instagram.com/construction_conversations/", "Instagram", "Platform: Instagram"),
        (f"{SUBSTACK}/", "Briefs", ""),
    ]),
    ("Explore", [
        ("episodes.html?q=reviewed%20as%20noted", "Reviewed as Noted", ""),
        ("reviews.html", "Reviews", ""),
        ("field-read.html", "Field Read", ""),
        ("tools.html", "Tools", ""),
        ("translator.html", "Translator", ""),
    ]),
    ("Work with us", [
        ("join.html#guest", "Be a Guest", ""),
        ("sponsors.html", "Tell your story", "Sponsor Link: Footer"),
    ]),
]


def _nav_li(base: str, href: str, text: str, *, event: str = "", cta: bool = False, pill: bool = False, current: str = "") -> str:
    on = current == href
    classes = []
    if cta:
        classes.append("nav-cta")
    if on:
        classes.append("is-current")
    attrs = [f'href="{base}{href}"']
    if classes:
        attrs.insert(0, f'class="{" ".join(classes)}"')
    if event:
        attrs.append(f'data-event="{event}"')
    if on:
        attrs.append('aria-current="true"')
    label = text
    if pill:
        label += '<span class="nav-new" aria-hidden="true">New</span>'
    li = ' class="is-current"' if on else ""
    return f'\n      <li{li}><a {" ".join(attrs)}>{label}</a></li>'


def nav_html(base: str, current: str = "") -> str:
    parts = []
    for h, t in NAV_ITEMS:
        if h == "field-memory.html":
            # NEW tag, analytics event, and the same current-page marks as the others.
            parts.append(_nav_li(
                base, h, t, event="Nav: Field Memory", pill=True, current=current,
            ))
        else:
            parts.append(_nav_li(base, h, t, current=current))
    parts.append(_nav_li(
        base, NAV_CTA[0], NAV_CTA[1],
        event="Nav: Skills", cta=True, current=current,
    ))
    return '<ul class="nav-links">' + "".join(parts) + '\n    </ul>'


def nav_search_link(base: str) -> str:
    """Icon link. Pagefind is not loaded here; the search page loads it on use."""
    return (
        f'<a class="nav-search" href="{base}search.html" aria-label="Search the archive" data-event="Nav: Search">'
        '<svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true">'
        '<circle cx="10.5" cy="10.5" r="6.25" fill="none" stroke="currentColor" stroke-width="2"></circle>'
        '<path d="M15.2 15.2 L20 20" fill="none" stroke="currentColor" stroke-width="2"></path>'
        '</svg></a>'
    )


def foot_html(base: str) -> str:
    groups = []
    for label, items in FOOT_ITEMS:
        links = []
        for h, t, ev in items:
            href = h if h.startswith("http") else base + h
            ext = ' target="_blank" rel="noopener"' if h.startswith("http") else ""
            evt = f' data-event="{ev}"' if ev else ""
            links.append(f'        <a href="{href}"{evt}{ext}>{t}</a>')
        groups.append(
            '      <div class="foot-group">\n'
            f'        <span class="foot-label">{label}</span>\n'
            + "\n".join(links) + "\n"
            "      </div>"
        )
    return '<div class="foot-links">\n' + "\n".join(groups) + "\n    </div>"


NAV_RE = re.compile(r'<ul class="nav-links">.*?</ul>', re.S)
# The menu button and the link list, so the search icon can sit with them.
NAV_CLUSTER_RE = re.compile(
    r'<button class="nav-toggle"[^>]*>.*?</button>\s*<ul class="nav-links">.*?</ul>',
    re.S,
)
# Templates (and rebuilt pages) nest group divs inside .foot-links, so stop at
# the </div> that closes the list, the one sitting just before the copyright.
FOOT_RE = re.compile(r'<div class="foot-links">.*?</div>(?=\s*<small>)', re.S)


def apply_chrome(page: str, base: str, current: str = "") -> str:
    def cluster(m):
        raw = m.group(0)
        button = re.match(r'<button class="nav-toggle".*?</button>', raw, re.S).group(0)
        # Links, then the search icon, then the menu button. On small screens
        # the list is taken out of flow, so the icon stays beside the button.
        return '<div class="nav-cluster">' + nav_html(base, current) + nav_search_link(base) + button + '</div>'

    if 'class="nav-search"' in page:
        page = NAV_RE.sub(lambda m: nav_html(base, current), page, count=1)
    else:
        page = NAV_CLUSTER_RE.sub(cluster, page, count=1)
    page = FOOT_RE.sub(lambda m: foot_html(base), page, count=1)
    return page


# ---------------------------------------------------------------------------
# Newsletter hook: the Construction Briefs pitch, with no lesson deck attached.

def newsletter_block(base: str = "", compact: bool = False, utm_source: str = "site-form") -> str:
    head = "" if compact else '<h2 class="display">The newsletter for the people who build</h2>'
    # `base` stays in the signature so existing callers keep working.
    del base
    return f'''<div class="newsletter-inner">
      {head}
      <p class="lede">Construction tech news, episode recaps, and insider takes from the show's guests. Weekly, free, on Substack.</p>
      <form class="nl-form" action="{SUBSTACK}/subscribe" method="get" data-event="Newsletter Submit">
        <input type="hidden" name="utm_source" value="{html.escape(utm_source)}">
        <input type="email" name="email" required placeholder="you@company.com" aria-label="Email address">
        <button type="submit" class="btn btn-primary">Subscribe</button>
      </form>
    </div>'''


NL_RE = re.compile(r'<div class="newsletter-inner">.*?</form>\s*</div>', re.S)


def apply_newsletter(page: str, base: str) -> str:
    return NL_RE.sub(lambda m: newsletter_block(base), page)


# ---------------------------------------------------------------------------
# Chapters (Phase 1.5)

def load_chapters():
    out = {}
    for f in sorted((ROOT / "data" / "chapters").glob("*.json")):
        try:
            d = json.loads(f.read_text())
            out[d["slug"]] = d
        except Exception as e:
            print(f"WARNING chapters {f.name}: {e}")
    return out


def t2s(t: str) -> int:
    s = 0
    for p in t.split(":"):
        s = s * 60 + int(p)
    return s


def clock(secs: int) -> str:
    """00:00 under an hour, H:MM:SS at an hour and beyond. Round-trips through t2s."""
    secs = max(0, int(secs))
    h, rem = divmod(secs, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


def clock_words(secs: int) -> str:
    secs = max(0, int(secs))
    if secs == 0:
        return "the start"
    h, rem = divmod(secs, 3600)
    m, s = divmod(rem, 60)
    parts = []
    if h:
        parts.append("1 hour" if h == 1 else f"{h} hours")
    if m:
        parts.append("1 minute" if m == 1 else f"{m} minutes")
    if s or not parts:
        parts.append("1 second" if s == 1 else f"{s} seconds")
    return " ".join(parts)


def feed_chapter_doc(doc) -> dict:
    """Shape feed chapters like a hand-written chapters file, for chapters_block."""
    chs = (doc or {}).get("chapters") or []
    if not chs:
        return {}
    return {"chapters": [{"time": clock(c["start_sec"]), "title": c.get("title") or ""} for c in chs]}


def chapters_block(ch) -> str:
    if not ch or not ch.get("chapters"):
        return ""
    rows = []
    used = set()
    for c in ch["chapters"]:
        try:
            sec = t2s(c["time"])
        except (TypeError, ValueError):
            continue
        while sec in used:
            sec += 1
        used.add(sec)
        title = esc(c.get("title") or "")
        # id + data-pagefind-title makes this list item its own sub-result.
        # Weight 10 (the max) puts the chapter title above transcript prose.
        rows.append(
            f'<li id="ch-{sec}" data-pagefind-title="{title}" data-pagefind-weight="10">'
            f'<a class="chapter" href="#t={sec}" data-t="{sec}" data-event="Chapter Seek">'
            f'<span class="stamp" data-pagefind-ignore>{esc(c["time"])}</span><span>{title}</span></a></li>'
        )
    return f'''<div class="sec-label" style="margin-top:40px;">In this episode</div>
  <ol class="chapters">{"".join(rows)}</ol>
  <p class="stamp dim">Timestamps are from the recording and may drift a minute or two from the published edit.</p>'''


def chapter_title_at(ch, sec: int) -> str:
    best_t, best = -1, ""
    for c in (ch or {}).get("chapters") or []:
        try:
            t = t2s(c["time"])
        except (TypeError, ValueError):
            continue
        if t <= sec and t >= best_t:
            best_t, best = t, c.get("title") or ""
    return best


def transcript_block(paragraphs, ch, cues=None) -> str:
    """Collapsed transcript. Paragraphs are already in the HTML; JS only seeks and opens.

    Caption cues are indexed separately (visually hidden) so a search hit can
    seek to that caption, not the start of a 20-45s paragraph.
    """
    if not paragraphs:
        return ""
    chapters = []
    for c in (ch or {}).get("chapters") or []:
        try:
            chapters.append((t2s(c["time"]), c.get("title") or ""))
        except (TypeError, ValueError, KeyError):
            continue
    chapters.sort(key=lambda x: x[0])

    def chapter_at(start: int):
        idx = -1
        for i, (t, _name) in enumerate(chapters):
            if t <= start:
                idx = i
            else:
                break
        return idx

    groups = []
    for p in paragraphs:
        idx = chapter_at(int(p["start_sec"]))
        if not groups or groups[-1][0] != idx:
            title = chapters[idx][1] if idx >= 0 else ""
            groups.append((idx, title, []))
        groups[-1][2].append(p)

    cue_list = sorted(
        (c for c in (cues or []) if (c.get("text") or "").strip()),
        key=lambda c: int(c["start_sec"]),
    )
    flat = [p for _i, _t, paras in groups for p in paras]
    body = []
    cue_at = 0
    flat_i = 0
    cue_ids = set()
    para_ids = set()
    for _idx, title, paras in groups:
        # The chapter list item is the searchable chapter title. Ignore this
        # visible heading so it is not indexed a second time.
        if title:
            body.append(f'<h2 class="tx-ch" data-pagefind-ignore>{esc(title)}</h2>')
        ch_title = esc(title or "Transcript")
        for p in paras:
            start = int(p["start_sec"])
            end = int(p["end_sec"])
            anchor = start
            while anchor in para_ids:
                anchor += 1
            para_ids.add(anchor)
            nxt = flat[flat_i + 1]["start_sec"] if flat_i + 1 < len(flat) else 10**9
            flat_i += 1
            mine = []
            while cue_at < len(cue_list) and int(cue_list[cue_at]["start_sec"]) < int(nxt):
                c = cue_list[cue_at]
                cue_at += 1
                sec = int(c["start_sec"])
                while sec in cue_ids:
                    sec += 1
                cue_ids.add(sec)
                mine.append(
                    f'<span class="tx-cue" aria-hidden="true" id="c-{sec}" '
                    f'data-pagefind-title="{ch_title}" data-pagefind-weight="0.3">'
                    f'{esc(c["text"])}</span>'
                )
            words = clock_words(start)
            # Visible text is one paragraph. Pagefind reads the caption cues
            # instead, so a hit seeks to that caption.
            body.append(
                f'<p class="tx-p" id="t-{anchor}" data-start="{start}" data-end="{end}">'
                f'<a class="tx-time stamp" href="#t={start}" data-t="{start}" data-event="Transcript Seek" '
                f'data-pagefind-ignore aria-label="Seek to {esc(words)}">{esc(clock(start))}</a>'
                f'<span class="tx-text" data-pagefind-ignore>{esc(p["text"])}</span>'
                f'{"".join(mine)}'
                f'<button type="button" class="tx-copy" data-t="{anchor}" data-event="Moment Link Copied" '
                f'data-pagefind-ignore aria-label="Copy link to this moment, {esc(words)}">Copy link to this moment</button>'
                f'</p>'
            )
    inner = "\n".join(body)
    return (
        '<details class="transcript" id="transcript">\n'
        '  <summary data-event="Transcript Open">'
        '<span class="when-closed">Show full transcript</span>'
        '<span class="when-open">Hide transcript</span></summary>\n'
        '  <p class="stamp dim tx-note">Machine-generated transcript; may contain errors.</p>\n'
        f'{inner}\n'
        '</details>'
    )


def quotes_block(ch) -> str:
    if not ch or not ch.get("quotes"):
        return ""
    parts = []
    used = set()
    for x in ch["quotes"]:
        sec = None
        if x.get("time"):
            try:
                sec = t2s(x["time"])
            except (TypeError, ValueError):
                sec = None
        attrs = ""
        if sec is not None:
            while sec in used:
                sec += 1
            used.add(sec)
            ch_title = esc(chapter_title_at(ch, sec) or "Quote")
            attrs = f' id="q-{sec}" data-pagefind-title="{ch_title}" data-pagefind-weight="4"'
        link = ""
        if sec is not None and x.get("time"):
            link = (
                f' · <a class="chapter" href="#t={t2s(x["time"])}" data-t="{t2s(x["time"])}" '
                f'data-event="Chapter Seek" data-pagefind-ignore>{esc(x["time"])}</a>'
            )
        parts.append(
            f'<blockquote class="ep-quote"{attrs}><p>"{esc(x["text"])}"</p>'
            f'<cite>{esc(x.get("who", ""))}{link}</cite></blockquote>'
        )
    # The hand-written quote clock is not always the transcript cue. Keep the
    # quotes on the page, but let the transcript paragraph be the searchable moment.
    return (
        '<div data-pagefind-ignore>'
        '<div class="sec-label" style="margin-top:40px;">Worth writing down</div>'
        + "".join(parts) + '</div>'
    )


def mentions_block(ch) -> str:
    if not ch or not ch.get("mentions"):
        return ""
    pills = "".join(f'<span class="pill">{esc(m["name"])}</span>' for m in ch["mentions"])
    return f'<div class="sec-label" style="margin-top:40px;">Mentioned</div><div class="pills">{pills}</div>'


def guest_line(ch) -> str:
    g = (ch or {}).get("guest") or {}
    if not g.get("name"):
        return ""
    bits = [g["name"]] + [v for v in (g.get("title"), g.get("firm")) if v]
    return esc(" · ".join(bits))


def guest_name(ch) -> str:
    return ((ch or {}).get("guest") or {}).get("name") or ""


# slug -> [path title, ...]. Set from build.py before lessons are rendered.
_PATHS_BY_SLUG = {}


def set_path_index(paths):
    _PATHS_BY_SLUG.clear()
    for p in paths or []:
        title = p.get("title") or ""
        if not title:
            continue
        for it in p.get("items") or []:
            slug = (it.get("ep") or {}).get("slug")
            if not slug:
                continue
            bucket = _PATHS_BY_SLUG.setdefault(slug, [])
            if title not in bucket:
                bucket.append(title)


def paths_for(slug: str):
    return list(_PATHS_BY_SLUG.get(slug) or [])


def episode_search_head(ep, hand, roles, path_titles) -> str:
    """Pagefind meta and filters for one episode page. Not visible."""
    kind = "Episode" if ep.get("num") else "Roundtable"
    bits = [
        f'<meta data-pagefind-meta="kind:{kind}">',
        f'<meta data-pagefind-filter="type:{kind}">',
    ]
    iso = ep.get("date_iso") or ""
    if len(iso) >= 4 and iso[:4].isdigit():
        bits.append(f'<meta data-pagefind-filter="year:{iso[:4]}">')
    if ep.get("date"):
        bits.append(f'<meta data-pagefind-meta="date:{esc(ep["date"])}">')
    name = guest_name(hand)
    if name:
        bits.append(f'<meta data-pagefind-filter="guest:{esc(name)}">')
    for r in roles or []:
        bits.append(f'<meta data-pagefind-filter="role:{esc(r)}">')
    for title in path_titles or []:
        bits.append(f'<meta data-pagefind-filter="path:{esc(title)}">')
    return "\n".join(bits)


# ---------------------------------------------------------------------------
# Articles (Phase 2)

FM_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n", re.S)


def parse_md(path: Path):
    raw = path.read_text()
    m = FM_RE.match(raw)
    meta, body = {}, raw
    if m:
        for line in m.group(1).splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                meta[k.strip()] = v.strip()
        body = raw[m.end():]
    meta["slug"] = path.stem
    meta["body"] = nodash(body.strip())
    meta["episodes"] = [e.strip() for e in meta.get("episode", "").split(",") if e.strip()]
    return meta


def load_articles():
    arts = [parse_md(f) for f in (ROOT / "articles").glob("*.md")]
    arts.sort(key=lambda a: a.get("date", ""), reverse=True)
    return arts


def fmt_date(iso: str) -> str:
    try:
        from datetime import date
        y, mo, d = (int(x) for x in iso.split("-"))
        return date(y, mo, d).strftime("%b %-d, %Y")
    except Exception:
        return iso


def article_card(a, base: str = "") -> str:
    ep = a["episodes"][0] if a["episodes"] else ""
    ep_tag = f'<span class="stamp">From {esc(ep_label(ep)).replace("EP 0", "Ep ").replace("EP ", "Ep ")}</span>' if ep else ""
    sub = f'<p class="ep-desc">{esc(a.get("subtitle", ""))}</p>' if a.get("subtitle") else ""
    return f'''      <article class="ep-card art-card" data-type="{esc(a.get("type", ""))}">
        <div class="ep-meta"><span class="tag">{esc(a.get("type", "Article"))}</span><span class="stamp">{esc(fmt_date(a.get("date", "")).upper())}</span>{ep_tag}</div>
        <h3><a href="{base}articles/{a["slug"]}.html">{esc(a["title"])}</a></h3>
        {sub}
        <div class="ep-actions"><a href="{base}articles/{a["slug"]}.html">Read →</a><span class="stamp">By {esc(a.get("author", ""))}</span></div>
      </article>'''


_EP_INDEX = {}


def set_episode_index(episodes):
    _EP_INDEX.clear()
    for e in episodes:
        _EP_INDEX[e["slug"]] = e


def ep_label(slug: str) -> str:
    e = _EP_INDEX.get(slug)
    if not e:
        return slug
    if e["num"]:
        return f'EP {int(e["num"]):03d}'
    try:
        from datetime import date
        y, mo, _ = (int(x) for x in e["date_iso"].split("-"))
        return f'RAN {date(y, mo, 1).strftime("%b %Y")}'
    except Exception:
        return "Reviewed as Noted"


def article_heading_ids(body: str) -> str:
    """Give article sections stable ids so Pagefind can link a match to them."""
    n = 0

    def repl(m):
        nonlocal n
        if "id=" in m.group(0):
            return m.group(0)
        n += 1
        rest = m.group(0)[1 + len(m.group(1)):]
        return f'<{m.group(1)} id="s-{n}"{rest}'

    return re.sub(r"<(h[2-4])\b[^>]*", repl, body)


def article_description(a, limit: int = 160) -> str:
    """Subtitle when the file has one. Otherwise the opening text, so the
    meta description is never blank. The visible lede stays the subtitle."""
    sub = (a.get("subtitle") or "").strip()
    if sub:
        return sub
    text = re.sub(r"<[^>]+>", "", a.get("body") or "")
    text = html.unescape(text)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) <= limit:
        return text
    cut = text[: limit + 1].rsplit(" ", 1)[0].rstrip(".,;:")
    return cut + "..."


def article_jsonld(a) -> str:
    d = {
        "@context": "https://schema.org", "@type": "Article",
        "headline": a["title"], "datePublished": a.get("date", ""),
        "author": {"@type": "Person", "name": a.get("author", "")},
        "publisher": {"@type": "Organization", "name": "Construction Conversations"},
        "mainEntityOfPage": f"https://constructionconversations.com/articles/{a['slug']}.html",
        "description": article_description(a),
    }
    return json.dumps(d, indent=2)


def build_articles(arts, episodes, tpl_dir: Path):
    out_dir = SITE / "articles"
    out_dir.mkdir(exist_ok=True)
    tpl = (tpl_dir / "article.html").read_text()
    for a in arts:
        eps = [e for e in (_EP_INDEX.get(s) for s in a["episodes"]) if e]
        ep_block = ""
        if eps:
            cards = "".join(
                f'<div class="ep-card"><div class="ep-meta"><span class="tag">{ep_label(e["slug"])}</span>'
                f'<span class="stamp">{esc(e["date"]).upper()}</span></div>'
                f'<h3><a href="../episodes/{e["slug"]}.html">{esc(e["display_title"])}</a></h3>'
                f'<audio controls preload="none" data-src="{e["audio"]}"></audio></div>' for e in eps)
            ep_block = (
                '<div data-pagefind-ignore>'
                '<div class="sec-label" style="margin-top:40px;">Listen to the episode</div>'
                f'{cards}</div>'
            )
        page = tpl
        year = (a.get("date") or "")[:4]
        pf = [
            '<meta data-pagefind-meta="kind:Article">',
            '<meta data-pagefind-filter="type:Article">',
        ]
        if len(year) == 4 and year.isdigit():
            pf.append(f'<meta data-pagefind-filter="year:{year}">')
            pf.append(f'<meta data-pagefind-meta="date:{esc(fmt_date(a.get("date", "")))}">')
        for k, v in {
            "{{TITLE}}": esc(a["title"]),
            "{{SUBTITLE}}": esc(a.get("subtitle", "")),
            "{{META_DESC}}": esc(article_description(a)),
            "{{TYPE}}": esc(a.get("type", "Article")),
            "{{DATE}}": esc(fmt_date(a.get("date", "")).upper()),
            "{{AUTHOR}}": esc(a.get("author", "")),
            "{{BODY}}": article_heading_ids(a["body"]),
            "{{EPISODE_BLOCK}}": ep_block,
            "{{SUBSTACK_URL}}": a.get("substack", SUBSTACK),
            "{{JSONLD}}": article_jsonld(a),
            "{{PAGEFIND_HEAD}}": "\n".join(pf),
            "{{NEWSLETTER}}": newsletter_block("../"),
        }.items():
            page = page.replace(k, v)
        (out_dir / f'{a["slug"]}.html').write_text(apply_chrome(page, "../"))
    index = (tpl_dir / "articles.html").read_text()
    types = sorted({a.get("type", "") for a in arts})
    filters = "".join(f'<button class="filter" data-type="{esc(t)}">{esc(t)}</button>' for t in types)
    index = index.replace("{{ARTICLE_COUNT}}", str(len(arts)))
    index = index.replace("{{FILTERS}}", filters)
    index = index.replace("{{ARTICLES}}", "\n".join(article_card(a) for a in arts))
    index = index.replace("{{NEWSLETTER}}", newsletter_block(""))
    (SITE / "articles.html").write_text(apply_chrome(index, "", current="articles.html"))
    print(f"Wrote site/articles.html + {len(arts)} article pages")


def episode_articles_block(slug: str, arts) -> str:
    hits = [a for a in arts if slug in a["episodes"]]
    if not hits:
        return ""
    links = "".join(
        f'<a class="path-pill" href="../articles/{a["slug"]}.html">{esc(a.get("type", "Article"))}: {esc(a["title"])} →</a>'
        for a in hits)
    return f'<div class="sec-label" style="margin-top:40px;">Read the written version</div><div class="path-pills">{links}</div>'


# ---------------------------------------------------------------------------
# Tools database (Phase 2)

def load_tools():
    p = ROOT / "data" / "tools.json"
    return json.loads(p.read_text()) if p.exists() else {"tools": [], "sponsors": []}


def load_radar():
    p = ROOT / "data" / "radar.json"
    return json.loads(p.read_text()) if p.exists() else {"companies": []}


def load_radar_exclude():
    """Majors that never belong on a discovery page. Editable list."""
    p = ROOT / "data" / "radar_exclude.json"
    return set(json.loads(p.read_text())) if p.exists() else set()


def _norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


EP_REF = re.compile(r"[Ee]p\.?\s*(\d+)")


def radar_matches(company, tools_data):
    """Practitioner mentions from the insights pipeline matching this company."""
    cn = _norm(company["name"])
    out = []
    for t in tools_data.get("tools", []):
        tn = _norm(t["name"])
        if tn == cn or (len(tn) > 5 and (tn in cn or cn in tn)):
            out += [m for m in t["mentions"] if m["source"] == "Practitioner"]
    return out


def coverage_episodes(company):
    return [f"ep-{int(n):03d}" for n in EP_REF.findall(company.get("coverage", ""))]


def tool_anchor(name: str, seen: dict) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-") or "tool"
    n = seen.get(base, 0) + 1
    seen[base] = n
    return base if n == 1 else f"{base}-{n}"


def build_tools(tools_data, tpl_dir: Path, radar=None):
    radar = radar or load_radar()
    exclude = load_radar_exclude()
    proven_rows, radar_rows, csv_rows = [], [], []
    seen_anchors = {}
    cats = sorted({c for co in radar.get("companies", []) for c in co.get("categories", [])})
    n_proven = 0
    for co in sorted(radar.get("companies", []), key=lambda c: c["name"].lower()):
        if co["name"] in exclude:
            continue
        mentions = radar_matches(co, tools_data)
        eps = sorted(set([m["episode"] for m in mentions] + coverage_episodes(co)))
        heard = bool(eps)
        cat_attr = esc("|".join(co.get("categories", [])))
        meta_bits = [b for b in (co.get("stage") if co.get("stage") not in ("", "Unknown") else "", co.get("hq", "")) if b]
        site_link = f'<a href="{esc(co["website"])}" target="_blank" rel="noopener">{esc(co["website"].replace("https://", "").replace("http://", "").rstrip("/"))}</a>' if co.get("website") else ""
        csv_rows.append([co["name"], "; ".join(co.get("categories", [])), co.get("stage", ""), co.get("hq", ""),
                        "yes" if heard else "", co.get("website", ""), co.get("oneliner", "")])
        anchor = tool_anchor(co["name"], seen_anchors)
        if heard:
            n_proven += 1
            ctx = "".join(
                f'<li><span class="stamp"><a href="episodes/{m["episode"]}.html">{esc(ep_label(m["episode"]))}</a> · {esc(m["guest"])}</span> {esc(m["context"])}</li>'
                for m in mentions[:3])
            ep_links = " ".join(f'<a href="episodes/{e}.html">{esc(ep_label(e))}</a>' for e in eps)
            proven_rows.append(f'''      <article class="ep-card tool-card" id="tool-{anchor}" data-pagefind-title="{esc(co["name"])}" data-cat="{cat_attr}" data-name="{esc(co["name"].lower())}">
        <div class="ep-meta"><span class="tag">{esc(co["categories"][0] if co.get("categories") else "Contech")}</span><span class="stamp">{esc(" · ".join(meta_bits)).upper()}</span></div>
        <h3 data-pagefind-weight="6">{esc(co["name"])}</h3>
        <p class="ep-desc" data-pagefind-weight="2">{esc(co.get("oneliner", ""))}</p>
        {f'<ul class="tool-ctx">{ctx}</ul>' if ctx else ""}
        <div class="ep-actions"><span class="stamp">Heard in:</span> {ep_links} {site_link}</div>
      </article>''')
        else:
            chips = "".join(f'<span class="pill">{esc(c)}</span>' for c in co.get("categories", []))
            radar_rows.append(f'''      <article class="radar-row" id="radar-{anchor}" data-pagefind-title="{esc(co["name"])}" data-cat="{cat_attr}" data-name="{esc(co["name"].lower())}">
        <div class="radar-head"><h3 data-pagefind-weight="3">{esc(co["name"])}</h3><span class="stamp">{esc(" · ".join(meta_bits)).upper()}</span></div>
        <p data-pagefind-weight="1">{esc(co.get("oneliner", ""))}</p>
        <div class="radar-foot">{chips} {site_link}</div>
      </article>''')
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Company", "Categories", "Stage", "HQ", "Heard on the show", "Website", "What they do"])
    w.writerows(csv_rows)
    (SITE / "assets").mkdir(exist_ok=True)
    (SITE / "assets" / "tools.csv").write_text(buf.getvalue())
    page = (tpl_dir / "tools.html").read_text()
    page = page.replace("{{PROVEN_COUNT}}", str(n_proven))
    page = page.replace("{{RADAR_COUNT}}", str(len(radar_rows)))
    page = page.replace("{{FILTERS}}", "".join(f'<button class="filter" data-type="{esc(c)}">{esc(c)}</button>' for c in cats))
    page = page.replace("{{PROVEN}}", "\n".join(proven_rows))
    page = page.replace("{{RADAR}}", "\n".join(radar_rows))
    page = page.replace("{{NEWSLETTER}}", newsletter_block(""))
    (SITE / "tools.html").write_text(apply_chrome(page, "", current="tools.html"))
    print(f"Wrote site/tools.html ({n_proven} proven on the show, {len(radar_rows)} on the radar, {len(exclude)} majors excluded) + assets/tools.csv")


def episode_tools_block(slug: str, data) -> str:
    names = sorted({t["name"] for t in data.get("tools", [])
                    if any(m["episode"] == slug and m["source"] == "Practitioner" for m in t["mentions"])})
    if not names:
        return ""
    return (f'<p class="stamp dim" style="margin-top:16px;">Tools this guest actually uses: {esc(", ".join(names))}. '
            f'<a href="../tools.html" style="color:var(--crane);">See the database →</a></p>')


# ---------------------------------------------------------------------------
# Free AI skills library. Source files: skills/<slug>/SKILL.md.
# Card copy: data/skills.json. Old lesson cards are retired.
# data/lessons.json remains only so episode pages keep their search roles.

LEGACY_PDFS = (
    "cc-expensive-lessons-deck.pdf",
    "cc-expensive-lessons-super.pdf",
    "cc-expensive-lessons-pm.pdf",
    "cc-expensive-lessons-exec.pdf",
    "cc-50-expensive-lessons.pdf",
)
# Addresses that never got their own page, plus the deck filenames above.
LEGACY_LIBRARY_PAGES = (
    "50-lessons.html",
    "50-lessons",
    "lessons-archive.html",
    "lessons-archive",
)
SKILL_NAME_RE = re.compile(r"^[a-z0-9-]{1,64}$")


def load_lessons():
    """Episode role tags for search. Not rendered as cards."""
    path = ROOT / "data" / "lessons.json"
    return json.loads(path.read_text()) if path.exists() else {"lessons": []}


def legacy_library_redirect(path: str) -> str:
    """Return /lessons.html when a missing path is an old deck or lessons URL."""
    raw = (path or "").split("?")[0].split("#")[0]
    name = raw.rstrip("/").rsplit("/", 1)[-1].lower()
    if name in LEGACY_PDFS or name in LEGACY_LIBRARY_PAGES:
        return "/lessons.html"
    return ""


def legacy_redirect_script() -> str:
    """Browser copy of legacy_library_redirect. Inlined on 404.html."""
    pdfs = ", ".join(f'"{name}":1' for name in LEGACY_PDFS)
    pages = ", ".join(f'"{name}":1' for name in LEGACY_LIBRARY_PAGES)
    return (
        "function legacyLibraryRedirect(pathname) {\n"
        f"  var pdfs = {{{pdfs}}};\n"
        f"  var pages = {{{pages}}};\n"
        "  var raw = String(pathname || '').split('?')[0].split('#')[0];\n"
        "  var name = raw.replace(/\\/+$/, '').split('/').pop().toLowerCase();\n"
        "  if (pdfs[name] || pages[name]) return '/lessons.html';\n"
        "  return '';\n"
        "}\n"
    )


def skill_frontmatter(text: str) -> dict:
    match = FM_RE.match(text)
    meta = {}
    if not match:
        return meta
    for line in match.group(1).splitlines():
        if ":" in line:
            key, value = line.split(":", 1)
            meta[key.strip()] = value.strip()
    return meta


def first_sentence(text: str) -> str:
    text = (text or "").strip()
    match = re.search(r".+?[.!?](?:\s|$)", text)
    return match.group(0).strip() if match else text


def skill_frontmatter_issues(name: str, description: str, folder: str = "") -> list:
    """Claude skill upload rules: name, description, folder name == name."""
    issues = []
    name = name or ""
    description = description or ""
    if not SKILL_NAME_RE.fullmatch(name):
        issues.append("name must be lowercase letters, numbers, and hyphens, 64 characters or fewer")
    if "anthropic" in name or "claude" in name:
        issues.append("name contains a reserved word (anthropic or claude)")
    if "<" in name or ">" in name:
        issues.append("name contains an XML tag")
    if folder and folder != name:
        issues.append(f"folder {folder!r} does not match name {name!r}")
    if not description.strip():
        issues.append("description is empty")
    if len(description) > 1024:
        issues.append(f"description is {len(description)} characters (max 1024)")
    if "<" in description and ">" in description:
        issues.append("description contains an XML tag")
    return issues


def write_skill_zip(dest: Path, slug: str, raw: bytes) -> None:
    """Zip with <slug>/SKILL.md at the top level, the Claude upload shape."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        info = zipfile.ZipInfo(f"{slug}/SKILL.md")
        info.compress_type = zipfile.ZIP_DEFLATED
        zf.writestr(info, raw)


def _skill_credit_html(skill, base: str) -> str:
    bits = []
    for credit in skill.get("credits") or []:
        raw_text = credit.get("text") or ""
        episode = credit.get("episode") or ""
        phrase = credit.get("link_phrase") or ""
        links = list(credit.get("links") or [])
        if not links and episode and phrase:
            links = [{"episode": episode, "phrase": phrase}]
        if links:
            text = esc(raw_text)
            for link in links:
                bit = link.get("phrase") or ""
                ep = link.get("episode") or ""
                if bit and ep and esc(bit) in text:
                    linked = f'<a href="{base}episodes/{esc(ep)}.html">{esc(bit)}</a>'
                    text = text.replace(esc(bit), linked, 1)
        else:
            text = esc(raw_text)
            if episode:
                label = esc(credit.get("label") or episode)
                text = f'{text} · <a href="{base}episodes/{esc(episode)}.html">{label}</a>' if text else f'<a href="{base}episodes/{esc(episode)}.html">{label}</a>'
        if text:
            bits.append(text)
    return " · ".join(bits)


def skill_panel_text(text: str) -> str:
    """On-page View text. Drops the leading frontmatter and the blank line under it.

    Copy, Download, and the Claude zip still use the full file.
    """
    match = FM_RE.match(text or "")
    if not match:
        return text or ""
    rest = (text or "")[match.end():]
    if rest.startswith("\n"):
        rest = rest[1:]
    return rest


def skill_card(skill, base: str = "") -> str:
    slug = skill["slug"]
    kind = "skill-card skill-card-compact" if skill.get("shelf") == "book" else "skill-card"
    filt = skill.get("filter") or ""
    filt_attr = f' data-filter="{esc(filt)}"' if filt else ""
    tags = []
    if skill.get("for"):
        tags.append(f'<span class="tag">{esc(skill["for"])}</span>')
    if skill.get("legal"):
        tags.append(f'<span class="pill">{esc(skill["legal"])}</span>')
    tag_row = f'<div class="ep-meta">{"".join(tags)}</div>' if tags else ""
    credit = _skill_credit_html(skill, base)
    credit_html = f'<p class="skill-credit">{credit}</p>' if credit else ""
    body = skill_panel_text(skill.get("_text") or "")
    prompt_id = f"prompt-{slug}"
    return (
        f'      <article class="{kind}" id="skill-{esc(slug)}"{filt_attr}>\n'
        f'        {tag_row}\n'
        f'        <h3 data-pagefind-weight="8">{esc(skill.get("title") or slug)}</h3>\n'
        f'        {credit_html}\n'
        f'        <p class="skill-line">{esc(skill.get("one_liner") or "")}</p>\n'
        f'        <div class="skill-actions">\n'
        f'          <details class="skill-view">\n'
        f'            <summary class="btn btn-ghost" data-event="Skill View: {esc(slug)}" '
        f'aria-controls="file-{esc(slug)}">'
        f'<span class="when-closed">View</span><span class="when-open">Close</span></summary>\n'
        f'          </details>\n'
        f'          <button type="button" class="btn btn-ghost skill-copy" data-event="Skill Copy: {esc(slug)}" '
        f'data-copy-file="skills/{esc(slug)}.md">Copy</button>\n'
        f'          <a class="btn btn-ghost skill-dl" href="skills/{esc(slug)}.md" download="cc-{esc(slug)}.md" '
        f'data-event="Skill Download: {esc(slug)}">Download</a>\n'
        f'          <a class="btn btn-ghost skill-zip" href="skills/{esc(slug)}.zip" download="cc-{esc(slug)}.zip" '
        f'data-event="Skill Claude Download: {esc(slug)}">Claude version</a>\n'
        f'          <pre class="skill-file" id="file-{esc(slug)}" data-pagefind-ignore>{esc(body)}</pre>\n'
        f'        </div>\n'
        f'        <div class="skill-prompt">\n'
        f'          <p class="stamp">Try it with</p>\n'
        f'          <p class="skill-prompt-text" id="{prompt_id}">{esc(skill.get("prompt") or "")}</p>\n'
        f'          <button type="button" class="btn btn-ghost" data-event="Skill Prompt Copy: {esc(slug)}" '
        f'data-copy-for="{prompt_id}">Copy prompt</button>\n'
        f'        </div>\n'
        f'      </article>'
    )


def load_skill_records():
    data = json.loads((ROOT / "data" / "skills.json").read_text())
    records = []
    broken = []
    for skill in data.get("skills") or []:
        slug = skill["slug"]
        path = ROOT / "skills" / slug / "SKILL.md"
        raw = path.read_bytes()
        text = raw.decode("utf-8")
        fm = skill_frontmatter(text)
        issues = skill_frontmatter_issues(fm.get("name", ""), fm.get("description", ""), slug)
        sentence = first_sentence(fm.get("description", ""))
        if skill.get("one_liner") and skill["one_liner"] != sentence:
            print(f"WARNING {slug}: one-liner in skills.json is not the first sentence of the description")
        row = dict(skill)
        row["_text"] = text
        row["_raw"] = raw
        row["_issues"] = issues
        if issues:
            broken.append(slug)
            print(f"SKILL CHECK {slug}: " + "; ".join(issues))
        else:
            desc_len = len(fm.get("description") or "")
            print(f"SKILL CHECK {slug}: ok (name {len(fm.get('name') or '')} chars, description {desc_len} chars)")
        records.append(row)
    if broken:
        print(f"Claude skill check: {len(broken)} of {len(records)} files break the upload rules: {', '.join(broken)}")
    else:
        print(f"Claude skill check: {len(records)} files, none break the upload rules")
    return records


def build_skills(tpl_dir: Path):
    records = load_skill_records()
    out_dir = SITE / "skills"
    out_dir.mkdir(parents=True, exist_ok=True)
    for skill in records:
        slug = skill["slug"]
        (out_dir / f"{slug}.md").write_bytes(skill["_raw"])
        write_skill_zip(out_dir / f"{slug}.zip", slug, skill["_raw"])
    guests = "\n".join(skill_card(s) for s in records if s.get("shelf") != "book")
    books = "\n".join(skill_card(s) for s in records if s.get("shelf") == "book")
    page = (tpl_dir / "lessons.html").read_text()
    pagefind = "\n".join([
        '<meta data-pagefind-meta="kind:Skill">',
        '<meta data-pagefind-filter="type:Skill">',
    ])
    page = page.replace("{{GUEST_SKILLS}}", guests)
    page = page.replace("{{BOOK_SKILLS}}", books)
    page = page.replace("{{PAGEFIND_HEAD}}", pagefind)
    page = page.replace("{{NEWSLETTER}}", newsletter_block("", utm_source="skills-library"))
    (SITE / "lessons.html").write_text(apply_chrome(page, "", current="lessons.html"))
    print(f"Wrote site/lessons.html ({len(records)} skills) + site/skills/*.md and *.zip")


def build_not_found(tpl_dir: Path):
    page = (tpl_dir / "404.html").read_text()
    page = page.replace("{{LEGACY_REDIRECT}}", legacy_redirect_script())
    # Root-absolute links. GitHub Pages serves this file at the missing URL.
    (SITE / "404.html").write_text(apply_chrome(page, "/"))
    print("Wrote site/404.html")


# ---------------------------------------------------------------------------
# Reviews (Phase 1.5)

def load_reviews(offline: bool):
    cache = ROOT / "data" / "reviews.json"
    reviews = json.loads(cache.read_text()) if cache.exists() else []
    if not offline:
        try:
            req = urllib.request.Request(APPLE_REVIEWS, headers={"User-Agent": "cc-site-builder"})
            feed = json.loads(urllib.request.urlopen(req, timeout=20).read())
            entries = feed.get("feed", {}).get("entry", [])
            if isinstance(entries, dict):
                entries = [entries]
            fresh = [{
                "title": e["title"]["label"], "text": e["content"]["label"],
                "rating": int(e["im:rating"]["label"]), "author": e["author"]["name"]["label"],
                "source": "Apple Podcasts",
            } for e in entries if "im:rating" in e]
            # keep any hand-added (LinkedIn etc.) reviews from the cache
            keep = [r for r in reviews if r.get("source") != "Apple Podcasts"]
            reviews = fresh + keep
            cache.write_text(json.dumps(reviews, indent=1))
        except Exception as e:
            print(f"Apple reviews skipped: {e}")
    return reviews


def build_reviews(reviews, tpl_dir: Path):
    cards = "".join(
        f'''      <article class="ep-card review">
        <div class="ep-meta"><span class="tag">{"★" * int(r.get("rating", 5))}</span><span class="stamp">{esc(r.get("source", ""))}</span></div>
        <h3>{esc(r.get("title", ""))}</h3>
        <p class="ep-desc">{esc(r.get("text", ""))}</p>
        <p class="stamp">{esc(r.get("author", ""))}</p>
      </article>''' for r in reviews)
    page = (tpl_dir / "reviews.html").read_text()
    page = page.replace("{{REVIEWS}}", cards).replace("{{RATE_URL}}", APPLE_RATE)
    page = page.replace("{{NEWSLETTER}}", newsletter_block(""))
    (SITE / "reviews.html").write_text(apply_chrome(page, ""))
    print(f"Wrote site/reviews.html ({len(reviews)} reviews)")


# ---------------------------------------------------------------------------
# Join In + stories (Phase 3)

def load_stories():
    stories = [parse_md(f) for f in (ROOT / "stories").glob("*.md")]
    stories.sort(key=lambda s: s.get("date", ""), reverse=True)
    return stories


def build_join(stories, tpl_dir: Path):
    page = (tpl_dir / "join.html").read_text()
    page = page.replace("{{NEWSLETTER}}", newsletter_block(""))
    (SITE / "join.html").write_text(apply_chrome(page, "", current="join.html"))

    cards = "".join(
        f'''      <article class="ep-card story">
        <div class="ep-meta"><span class="tag">{esc(s.get("theme", "From the field"))}</span><span class="stamp">{esc(fmt_date(s.get("date", "")).upper())}</span></div>
        <h3>{esc(s["title"])}</h3>
        <div class="ep-body">{s["body"]}</div>
        <p class="stamp">{esc(s.get("author", "Anonymous"))}{(", " + esc(s["role"])) if s.get("role") else ""}</p>
      </article>''' for s in stories)
    sp = (tpl_dir / "stories.html").read_text()
    sp = sp.replace("{{STORIES}}", cards or '<p class="lede">The first stories are being reviewed. Yours could be here.</p>')
    sp = sp.replace("{{STORY_COUNT}}", str(len(stories)))
    sp = sp.replace("{{NEWSLETTER}}", newsletter_block(""))
    (SITE / "stories.html").write_text(apply_chrome(sp, ""))
    print(f"Wrote site/join.html + site/stories.html ({len(stories)} stories)")


def build_translator(tpl_dir: Path):
    """Standalone /translator.html. Copy stays in data/translator.json."""
    data = json.loads((ROOT / "data" / "translator.json").read_text())
    templates = data.get("templates") or []
    if len(templates) < 25:
        raise SystemExit(f"data/translator.json: need at least 25 templates, found {len(templates)}")
    for i, line in enumerate(templates):
        if not isinstance(line, str) or "{phrase}" not in line:
            raise SystemExit(f"data/translator.json: template {i} must include {{phrase}}")
    url = data.get("subscribe_url") or ""
    if not url.startswith("https://constructionbriefs.substack.com/"):
        raise SystemExit("data/translator.json: subscribe_url must be the Construction Briefs URL")
    if len(data.get("buzzwords") or []) < 10:
        raise SystemExit("data/translator.json: buzzword list is missing")
    page = (tpl_dir / "translator.html").read_text()
    if "{{TRANSLATOR_JSON}}" not in page or "{{SUBSCRIBE_URL}}" not in page:
        raise SystemExit("templates/translator.html is missing build markers")
    if 'rel="noopener"' not in page:
        raise SystemExit("templates/translator.html subscribe link needs rel=\"noopener\"")
    lowered = page.lower()
    if "noreferrer" in lowered or "referrerpolicy" in lowered or "referrer-policy" in lowered:
        raise SystemExit("translator page must not set a stricter referrer policy")
    blob = json.dumps(data, ensure_ascii=False).replace("<", "\\u003c")
    page = page.replace("{{TRANSLATOR_JSON}}", blob)
    page = page.replace("{{SUBSCRIBE_URL}}", html.escape(url, quote=True))
    if "{{" in page:
        raise SystemExit("translator template has an unfilled build marker")
    (SITE / "translator.html").write_text(apply_chrome(page, "", current="translator.html"))
    print(f"Wrote site/translator.html ({len(templates)} templates)")


def build_field_read(tpl_dir: Path):
    page = (tpl_dir / "field-read.html").read_text()
    (SITE / "field-read.html").write_text(apply_chrome(page, "", current="field-read.html"))
    print("Wrote site/field-read.html")


def build_field_memory(tpl_dir: Path):
    page = (tpl_dir / "field-memory.html").read_text()
    (SITE / "field-memory.html").write_text(apply_chrome(page, "", current="field-memory.html"))
    print("Wrote site/field-memory.html")


# ---------------------------------------------------------------------------
# Link previews and canonical URLs. Applied once after every page is written.

SITE_ORIGIN = "https://constructionconversations.com"
SHARE_IMAGE = SITE_ORIGIN + "/assets/img/cover-art.jpg"
SHARE_SITE_NAME = "Construction Conversations"
SPECIAL_REDIRECT_RE = re.compile(r"^episodes/special-\d+\.html$")
TITLE_RE = re.compile(r"<title>(.*?)</title>", re.S)
DESC_RE = re.compile(r'<meta name="description" content="(.*?)">')
COMMENT_RE = re.compile(r"<!--.*?-->", re.S)
SHARE_LINE_RE = re.compile(
    r'(?:'
    r'<link rel="canonical" href="https://constructionconversations\.com/[^"]*">'
    r'|<meta property="og:(?:type|site_name|title|description|url|image)" content="[^"]*">'
    r'|<meta name="twitter:card" content="summary">'
    r')\n'
)


def page_canonical_url(rel: str) -> str:
    """Absolute URL for a generated page. Homepage is the site root."""
    if rel == "index.html":
        return SITE_ORIGIN + "/"
    return SITE_ORIGIN + "/" + rel


def share_tags_html(rel: str, title: str, description: str) -> str:
    # Title and description are already escaped in the generated HTML.
    title_attr = title
    desc_attr = description
    lines = []
    # 404 is served at the missing URL, so it gets no canonical or og:url.
    if rel != "404.html":
        url = page_canonical_url(rel)
        lines.append(f'<link rel="canonical" href="{url}">')
    lines.extend([
        '<meta property="og:type" content="website">',
        f'<meta property="og:site_name" content="{SHARE_SITE_NAME}">',
        f'<meta property="og:title" content="{title_attr}">',
        f'<meta property="og:description" content="{desc_attr}">',
    ])
    if rel != "404.html":
        lines.append(f'<meta property="og:url" content="{page_canonical_url(rel)}">')
    lines.extend([
        f'<meta property="og:image" content="{SHARE_IMAGE}">',
        # cover-art.jpg is square, so the compact card matches the image.
        '<meta name="twitter:card" content="summary">',
    ])
    return "\n".join(lines) + "\n"


def apply_share_tags(page: str, rel: str) -> str:
    """Insert preview tags from the page's existing title and description."""
    if SPECIAL_REDIRECT_RE.fullmatch(rel):
        return page
    # Episode templates mention <title> inside a comment; read the real tags.
    head = COMMENT_RE.sub("", page.split("</head>", 1)[0])
    title_m = TITLE_RE.search(head)
    desc_m = DESC_RE.search(head)
    if not title_m or not desc_m:
        return page
    page = SHARE_LINE_RE.sub("", page)
    insert_at = DESC_RE.search(page).end()
    block = share_tags_html(rel, title_m.group(1), desc_m.group(1))
    return page[:insert_at] + "\n" + block + page[insert_at:].lstrip("\n")


def apply_share_tags_to_site():
    n = 0
    for path in sorted(SITE.rglob("*.html")):
        rel = path.relative_to(SITE).as_posix()
        raw = path.read_text()
        out = apply_share_tags(raw, rel)
        if out != raw:
            path.write_text(out)
            n += 1
    print(f"Wrote share tags on {n} pages")
    apply_css_cache_bust_to_site()


CSS_HREF_RE = re.compile(r'(href="(?:\.\./|/)?assets/css/style\.css)(?:\?v=[^"]*)?(")')


def apply_css_cache_bust_to_site():
    """Append ?v=<8-char sha256> so GitHub Pages does not serve a stale stylesheet."""
    digest = hashlib.sha256((SITE / "assets/css/style.css").read_bytes()).hexdigest()[:8]
    n = 0
    for path in sorted(SITE.rglob("*.html")):
        raw = path.read_text()
        out = CSS_HREF_RE.sub(rf"\1?v={digest}\2", raw)
        if out != raw:
            path.write_text(out)
            n += 1
    print(f"Cache-busted style.css?v={digest} on {n} pages")
