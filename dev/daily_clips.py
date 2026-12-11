#!/usr/bin/env -S uv run
# /// script
# requires-python = ">=3.12"
# dependencies = [
#     "anthropic>=0.97.0",
#     "beautifulsoup4>=4.14.3",
#     "curl-cffi>=0.15.0",
#     "lxml>=6.1.0",
#     "playwright>=1.58.0",
#     "python-docx>=1.2.0",
#     "python-dotenv>=1.2.2",
#     "requests>=2.33.1",
#     "google-genai>=1.73.1",
#     "google-api-python-client>=2.162.0",
#     "google-auth-oauthlib>=1.2.1",
#     "google-auth-httplib2>=0.2.0",
#     "pillow>=11.1.0",
#     "eventregistry>=9.1.0",
#     "vaderSentiment>=3.3.2",
#     "google-cloud-discoveryengine>=0.13.0",
# ]
# ///
"""
Daily press clips pipeline for Governor Moore's communications team.

Fetches news from a configurable source (Google News or NewsAPI.ai),
runs LLM-powered relevance screening and deep analysis, then generates
formatted reports in Markdown, Word, and optionally an infographic.

Usage:
    uv run dev/daily_clips.py                          # gnews + Gemini (defaults)
    uv run dev/daily_clips.py --source newsapiai       # NewsAPI.ai + Gemini
    uv run dev/daily_clips.py --model haiku            # gnews + Haiku
    uv run dev/daily_clips.py --infographic            # Include infographic
    uv run dev/daily_clips.py --vader                   # Use VADER sentiment scores
    uv run dev/daily_clips.py --clear-cache            # Re-fetch articles (ignores today's cache)
    uv run dev/daily_clips.py --debug                  # Subset of sections, 3 keywords, 5 results
    uv run dev/daily_clips.py --compare                # Both models side-by-side
"""

import asyncio
import json
import os
import re
import sys
import textwrap
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import anthropic
from google import genai
from google.genai import types
from dotenv import load_dotenv
from docx import Document
from docx.shared import Pt, RGBColor
from docx.oxml.ns import qn
from docx.oxml import OxmlElement
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_COLOR_INDEX

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

load_dotenv(Path(__file__).parent / ".env")

HAIKU_MODEL = "us.anthropic.claude-haiku-4-5-20251001-v1:0"
GEMINI_MODEL = "gemini-3-flash-preview"

SCOPES = ["https://www.googleapis.com/auth/drive.file"]
DRIVE_FOLDER_ID = os.environ.get("DRIVE_FOLDER_ID", "YOUR_DRIVE_FOLDER_ID")
CLIENT_SECRET_FILE = Path.home() / ".google_client_secret.json"
TOKEN_FILE = Path.home() / ".google_client_token.json"

PRIORITY_THRESHOLD = 0.7
RELEVANCE_THRESHOLD = 0.4

# ── Keyword configuration ───────────────────────────────────────────────────
# Each section has: keywords (list[str]), analyze (bool — deep LLM analysis or
# headline-only), and max_results per keyword query.
# A "+" in a keyword string means boolean AND for the search engine.

SECTIONS = {
    "priority": {
        "title": "Priority Governor Moore Mentions",
        "keywords": [
            "Governor Wes Moore",
            "Budget + Maryland + Governor Wes Moore",
            "Redistricting + Maryland",
            "National Guard + Maryland",
            "National Guard + Baltimore",
            "Avelo Airlines + Governor Wes Moore",
            "Senate President Bill Ferguson + Governor Wes Moore",
            "David Turner",
            "Carter Elliott",
            "Ammar Moussa",
            "Rhyan Lake",
        ],
        "analyze": True,
        "max_results": 50,
        "max_display": 15,
    },
    "national_local": {
        "title": "National and Local Headlines",
        "keywords": [
            "Budget + Maryland",
            "Redistricting",
            "National Guard",
            "Avelo Airlines",
            "Maryland Public Schools",
            "Data Centers + Maryland",
            "Maryland General Assembly",
            "Maryland legislature",
            "Senate President Bill Ferguson",
            "Public safety + Maryland",
            "Public schools + Maryland",
            "Blueprint for Maryland's Future",
            "Climate change + Maryland",
            "General Assembly + budget + Maryland",
            "Reparations Commission + Maryland",
            "Second Look Act + Maryland",
            "Child Victims Act + Maryland",
            "Maryland Freedom Caucus + Governor Wes Moore",
            "Executive order + Maryland",
            "Federal workers + Maryland",
            "DOGE + Maryland",
            "FBI headquarters",
        ],
        "analyze": True,
        "max_results": 10,
        "max_display": 8,
    },
    "other_moore": {
        "title": "Other Governor Moore Mentions",
        "keywords": [
            "Governor Wes Moore",
            "David Turner",
            "Rhyan Lake",
            "Ammar Moussa",
            "Carter Elliott",
        ],
        "analyze": True,
        "max_results": 50,
        "max_display": 10,
    },
    "constitutional": {
        "title": "Constitutional Offices / Senior Staff",
        "keywords": [
            "Dawn Moore + Maryland",
            "Aruna Miller",
            "Dereck Davis + Maryland",
            "Brooke Lierman",
            "Lester Davis + Maryland",
            "Manny Welsh + Maryland",
            "Chichi Nyagah-Nash",
            "Michael Huber + Maryland",
        ],
        "analyze": True,
        "max_results": 10,
        "max_display": 8,
    },
    "agencies": {
        "title": "Agencies and Cabinet Members",
        "keywords": [
            "Lester Davis + Maryland",
            "Manny Welsh + Maryland",
            "Chichi Nyagah-Nash",
            "Michael Huber + Maryland",
            "Atif Chaudhry",
            "Jake Day + Maryland",
            "Rafael Lopez + Maryland",
            "Batsy Fox Tolentino",
            "Josh Kurtz + Maryland",
            "Katie Savage + Maryland",
            "Carolyn Scruggs + Maryland",
            "Jonny Dorsey + Maryland",
            "Portia Wu + Maryland",
            "Kevin Atticks + Maryland",
            "Serena McIlwain",
            "Russell Strickland + Maryland",
            "Dr. Meena Seshamani",
            "Carmel Roques",
            "Carol Beatty + Maryland",
            "Rebecca Flora + Maryland",
            "Ed Rothstein + Maryland",
            "Dr. Sanjay Rai + Maryland",
            "Emily Keller + Maryland",
            "Col. Roland Butler",
            "Susan Lee + Maryland",
            "Mollie Byron + Maryland",
            "Dr. Carey Wright + Maryland",
            "Kamal Essaheb",
            "Maria Martinez + Maryland",
            "Carmel Martin + Maryland",
            "Harry Coker Jr.",
            "Asma Mirza + Maryland",
            "Usherla DeBerry",
            "Paul Pinsky + Maryland",
            "Marc Nicole + Maryland",
            "Samantha Biddle + Maryland",
            "Maryland Department of Planning",
            "Maryland Department of Aging",
            "Maryland Department of Agriculture",
            "Maryland Department of Budget and Management",
            "Maryland Department of Disabilities",
            "Maryland Department of Education",
            "Maryland Department of Emergency Management",
            "Maryland Department of the Environment",
            "Maryland Department of General Services",
            "Maryland Department of Health",
            "Maryland Department of Housing and Community Development",
            "Maryland Department of Human Services",
            "Maryland Department of Information Technology",
            "Maryland Department of Juvenile Services",
            "Maryland Department of Labor",
            "Maryland Department of Natural Resources",
            "Maryland Department of Public Safety and Correctional Services",
            "Maryland State Police + homicide",
            "Maryland State Police + death",
            "Maryland Department of Transportation",
            "Maryland Department of Veterans & Military Families",
            "Maryland Higher Education Commission",
            "Adjutant General of Maryland",
            "Maryland Department of Service and Civic Innovation",
            "Maryland Department of Commerce",
            "Department of Social and Economic Mobility + Maryland",
        ],
        "analyze": True,
        "max_results": 10,
        "max_display": 10,
    },
}


def log(msg: str):
    print(msg, file=sys.stderr, flush=True)


# ── LLM helpers ─────────────────────────────────────────────────────────────


async def _call_llm(prompt: str, max_tokens: int, use_gemini: bool, retries: int = 2) -> dict:
    for attempt in range(retries + 1):
        try:
            if use_gemini:
                client = genai.Client(api_key=os.environ.get("GEMINI_API_KEY"))
                config = types.GenerateContentConfig(
                    thinking_config=types.ThinkingConfig(thinking_level="HIGH"),
                )
                resp = await client.aio.models.generate_content(
                    model=GEMINI_MODEL, contents=prompt, config=config,
                )
                return _parse_json(resp.text.strip())
            else:
                client = anthropic.AsyncAnthropicBedrock()
                resp = await client.messages.create(
                    model=HAIKU_MODEL,
                    max_tokens=max_tokens,
                    messages=[{"role": "user", "content": prompt}],
                )
                return _parse_json(resp.content[0].text.strip())
        except Exception as e:
            if attempt < retries:
                log(f"  LLM retry {attempt + 1}/{retries}: {e}")
            else:
                raise


def _parse_json(raw: str) -> dict:
    if "```" in raw:
        match = re.search(r"```(?:json)?\s*(.*?)\s*```", raw, re.DOTALL)
        if match:
            raw = match.group(1)
        else:
            raw = raw.replace("```json", "").replace("```", "")
    raw = raw.strip()
    start = raw.find('{')
    end = raw.rfind('}')
    if start != -1 and end != -1:
        raw = raw[start:end+1]
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        raw = re.sub(r',\s*([\]}])', r'\1', raw)
        try:
            return json.loads(raw)
        except json.JSONDecodeError as e:
            log(f"  Failed to parse JSON even after cleanup. Raw start: {raw[:100]}...")
            raise e


# ── Analysis ────────────────────────────────────────────────────────────────

_RELEVANCE_PROMPT = """\
    This article was found by searching for: "{search_kw}"

    Rate relevance (0.0 to 1.0): is "{search_kw}" a PRIMARY SUBJECT of this article?

    - 1.0 = "{search_kw}" is the central subject of the article.
    - 0.7 = "{search_kw}" is a major subject but shares focus with another topic.
    - 0.4 = "{search_kw}" is mentioned but the article is primarily about something else.
    - 0.0 = No meaningful connection. Wrong state, wrong person, or unrelated topic.

    An article about a former staffer, associate, or ally is NOT about the search
    subject unless the search subject is a central focus of the article's narrative.
    Articles about events in other states = 0.0 unless Maryland is explicitly involved."""


async def _screen_one(sem: asyncio.Semaphore, art: dict, use_gemini: bool) -> float:
    """Relevance-only call for headline sections."""
    search_kw = art.get("_search_keyword", "")
    body = art.get("body", "")
    body_block = f"\n--- ARTICLE TEXT ---\n{body[:8000]}\n--- END ---" if body else ""
    prompt = textwrap.dedent(f"""\
        You are screening a news article for a Maryland government press clips digest.
        {_RELEVANCE_PROMPT.format(search_kw=search_kw)}

        Article: [{art['source']}] {art['title']}
        {body_block}

        Respond with ONLY a JSON object: {{"relevance": 0.9}}
    """)
    async with sem:
        try:
            result = await _call_llm(prompt, 128, use_gemini=use_gemini)
            return float(result.get("relevance", 0))
        except Exception:
            return 0.0


async def screen_relevance(articles: list[dict], use_gemini: bool) -> list[float]:
    sem = asyncio.Semaphore(10)
    tasks = [_screen_one(sem, art, use_gemini) for art in articles]
    return await asyncio.gather(*tasks)


async def _analyze_one(sem: asyncio.Semaphore, art: dict, use_gemini: bool) -> dict:
    """Combined relevance + deep analysis in one LLM call."""
    body_text = art.get("body", "")
    if not body_text or len(body_text.split()) < 50:
        return {"relevance": 0, "sentiment": 0, "byline": "", "bullets": [], "_no_text": True}
    truncated = body_text[:20000]
    search_kw = art.get("_search_keyword", "")

    prompt = textwrap.dedent(f"""\
        You are preparing press clips for Maryland Governor Wes Moore's communications team.
        Extract the most important passages from the article below in the style of an official
        government press clips digest.

        {_RELEVANCE_PROMPT.format(search_kw=search_kw)}

        Article source: {art['source']}
        Article title: {art['title']}
        Article URL: {art.get('link', 'N/A')}

        --- ARTICLE TEXT ---
        {truncated}
        --- END ---

        Provide a JSON object with:
        - "relevance": 0.0 to 1.0 as described above
        - "sentiment": -1.0 (very negative) to +1.0 (very positive) toward Governor Moore
        - "byline": "Day, Month Date, Time | By: Author Name".
          * STRICT: NEVER use relative times like "21 hours ago." Convert to absolute date/time format.
          * If the author name is missing, use "By: Staff Report".
          * If the date/time is missing, use the article source instead.
        - "bullets": list of 5-8 strings. These should be the most important factual passages
          EXTRACTED from the article — key facts, figures, decisions, and context in the
          article's own voice. Follow these rules:
            * EXTRACT, do not summarize or editorialize. Pull the most newsworthy sentences
              and facts directly from the article text.
            * When the article contains direct quotes from Governor Moore or **[Gov. Moore]**,
              include EVERY such quote as its own bullet. Format: **[Gov. Moore]**: "exact quote text"
            * For quotes from other named speakers, include the most important 1-2 as bullets.
              Format: **[Speaker Name/Title]**: "exact quote text"
              Prefer longer, multi-sentence quotes that preserve full context.
            * DO NOT paraphrase quotes. Use only verbatim text from within quotation marks.
            * DO NOT fabricate quotes or attribute quotes to unnamed sources.
            * Factual bullets and quote bullets should be interleaved naturally — put quotes
              near the facts they relate to, not grouped at the end.

        IMPORTANT: Only include facts, quotes, and details explicitly present in the article.
        Never fabricate. Never write meta-commentary or analysis labels like "Why it matters."

        Respond with ONLY the JSON object.
    """)

    async with sem:
        try:
            return await _call_llm(prompt, 2048, use_gemini=use_gemini)
        except Exception as e:
            log(f"  Error analyzing '{art['title'][:50]}': {e}")
            return {"relevance": 0, "sentiment": 0, "byline": "", "bullets": []}


async def analyze_articles(articles: list[dict], use_gemini: bool) -> list[dict]:
    sem = asyncio.Semaphore(5)
    tasks = [_analyze_one(sem, art, use_gemini) for art in articles]
    return await asyncio.gather(*tasks)


def apply_vader_sentiment(articles: list[dict], analyzed: list[dict]):
    """Replace LLM sentiment scores with VADER compound scores."""
    from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer
    analyzer = SentimentIntensityAnalyzer()
    for art, result in zip(articles, analyzed):
        if result.get("_no_text"):
            continue
        text = art.get("body", "") or art.get("title", "")
        result["sentiment"] = round(analyzer.polarity_scores(text)["compound"], 2)


# ── Formatting helpers ──────────────────────────────────────────────────────


def score_bar(score: float) -> str:
    if score >= 0.5:
        return "\U0001f7e2"
    elif score >= 0.15:
        return "\U0001f7e1"
    elif score > -0.15:
        return "⚪"
    elif score > -0.5:
        return "\U0001f7e0"
    else:
        return "\U0001f534"


def _dedup_articles(articles: list[dict]) -> list[dict]:
    """Group articles with identical (normalized) titles. First seen becomes
    the primary; others are listed as 'also reported by'."""
    import unicodedata
    def _normalize(title: str) -> str:
        t = unicodedata.normalize("NFKD", title).lower()
        return re.sub(r"[^a-z0-9 ]", "", t).strip()

    groups: dict[str, list[dict]] = {}
    order: list[str] = []
    for art in articles:
        key = _normalize(art.get("title", ""))
        if not key:
            continue
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(art)

    deduped: list[dict] = []
    for key in order:
        group = groups[key]
        # TODO: pick most prominent source instead of first
        primary = group[0]
        if len(group) > 1:
            primary["_additional_coverage"] = [
                {"source": a["source"], "title": a["title"], "link": a.get("link", "")}
                for a in group[1:] if a.get("source")
            ]
        deduped.append(primary)
    return deduped


def _resolve_byline(art: dict, s: dict) -> str:
    byline = s.get("byline", "").strip()
    filler = ("not provided", "not available", "unable", "n/a")
    if byline and not any(f in byline.lower() for f in filler):
        return byline
    ts = art.get("time", "")
    if ts:
        try:
            dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
            return dt.strftime("%A, %B %d, %I:%M %p")
        except Exception:
            pass
    return ""


def _str_list(val) -> list[str]:
    """Coerce an LLM-returned list to a list of strings."""
    if not isinstance(val, list):
        return []
    return [str(item) if not isinstance(item, str) else item for item in val]


# ── Markdown report ─────────────────────────────────────────────────────────


def _md_article(art: dict, s: dict) -> list[str]:
    if s.get("_no_text"):
        return []
    lines = []
    sent = s.get("sentiment") or 0
    byline = _resolve_byline(art, s)
    title_str = f"**[{art['title']}]({art['link']})**" if art.get("link") else f"**{art['title']}**"
    kw_tag = f"  _({art['_search_keyword']})_" if art.get("_search_keyword") else ""
    lines.append(f"**{art['source']}**  {title_str} {score_bar(sent)} `{sent:+.2f}`{kw_tag}")
    if byline:
        lines.append(f"_{byline}_")
    lines.append("")
    for bullet in _str_list(s.get("bullets")):
        lines.append(f"- {bullet}")
    if art.get("_additional_coverage"):
        lines.append("- **ADDITIONAL COVERAGE:**")
        for cov in art["_additional_coverage"]:
            if cov.get("link"):
                lines.append(f"  - **{cov['source']}:** [{cov['title']}]({cov['link']})")
            else:
                lines.append(f"  - **{cov['source']}:** {cov['title']}")
    lines.append("")
    return lines


def _md_headline_list(articles: list[dict]) -> list[str]:
    lines = []
    for art in articles:
        tag = ""
        if art.get("_search_keyword"):
            tag = f" _({art['_search_keyword']})_"
        if art.get("link"):
            lines.append(f"- **{art['source']}:** [{art['title']}]({art['link']}){tag}")
        else:
            lines.append(f"- **{art['source']}:** {art['title']}{tag}")
        if art.get("_additional_coverage"):
            for cov in art["_additional_coverage"]:
                if cov.get("link"):
                    lines.append(f"  - **{cov['source']}:** [{cov['title']}]({cov['link']})")
                else:
                    lines.append(f"  - **{cov['source']}:** {cov['title']}")
    lines.append("")
    return lines


def format_report(section_results: dict, overall_score: float, overall_summary: str, source_label: str = "") -> str:
    now = datetime.now()
    date_str = now.strftime("%m/%d/%y")

    tag = f" ({source_label})" if source_label else ""
    lines = []
    lines.append(f"# GOVERNOR WES MOORE PRESS CLIPS{tag}")
    lines.append(f"## {date_str}")
    lines.append("")
    lines.append(f"**Overall Sentiment: {score_bar(overall_score)} `{overall_score:+.2f}`**")
    lines.append(f"> {overall_summary}")
    lines.append("")

    for section_key, section_cfg in SECTIONS.items():
        sr = section_results.get(section_key)
        if not sr or not sr["articles"]:
            continue

        lines.append("---")
        lines.append("")
        lines.append(f"## {section_cfg['title']}")
        lines.append("")

        max_display = section_cfg.get("max_display", len(sr["articles"]))
        if section_cfg["analyze"]:
            analyzed = sr.get("analyzed", [])
            for art, s in list(zip(sr["articles"], analyzed))[:max_display]:
                lines.extend(_md_article(art, s))
        else:
            lines.extend(_md_headline_list(sr["articles"][:max_display]))

    return "\n".join(lines)


# ── DOCX formatting ─────────────────────────────────────────────────────────


def _sentiment_color(score: float) -> RGBColor:
    if score >= 0.5:
        return RGBColor(0x2C, 0xA0, 0x2C)
    elif score >= 0.15:
        return RGBColor(0xC4, 0x9A, 0x00)
    elif score > -0.15:
        return RGBColor(0x66, 0x66, 0x66)
    elif score > -0.5:
        return RGBColor(0xD4, 0x7A, 0x00)
    else:
        return RGBColor(0xD6, 0x27, 0x28)


def _add_hyperlink(paragraph, text, url):
    url = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", url)
    part = paragraph.part
    r_id = part.relate_to(
        url,
        "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink",
        is_external=True,
    )
    hyperlink = OxmlElement("w:hyperlink")
    hyperlink.set(qn("r:id"), r_id)
    run_elem = OxmlElement("w:r")
    rPr = OxmlElement("w:rPr")
    for tag, attr, val in [
        ("w:color", "w:val", "1A73E8"),
        ("w:u", "w:val", "single"),
        ("w:b", None, None),
    ]:
        el = OxmlElement(tag)
        if attr:
            el.set(qn(attr), val)
        rPr.append(el)
    run_elem.append(rPr)
    t = OxmlElement("w:t")
    t.text = text
    run_elem.append(t)
    hyperlink.append(run_elem)
    paragraph._p.append(hyperlink)


def _add_highlighted_runs(paragraph, text, bold, italic):
    gov_pattern = re.compile(r'\b(Wes Moore|Governor Moore|Gov\. Moore|Moore)\b', re.IGNORECASE)
    pos = 0
    for m in gov_pattern.finditer(text):
        if m.start() > pos:
            run = paragraph.add_run(text[pos:m.start()])
            run.bold = bold
            run.italic = italic
        run = paragraph.add_run(m.group(0))
        run.bold = bold
        run.italic = italic
        run.font.highlight_color = WD_COLOR_INDEX.YELLOW
        pos = m.end()
    if pos < len(text):
        run = paragraph.add_run(text[pos:])
        run.bold = bold
        run.italic = italic


def _add_markdown_runs(paragraph, text: str, highlight: bool = False):
    pattern = re.compile(r'(\*{1,3})(.*?)\1')
    pos = 0
    for m in pattern.finditer(text):
        if m.start() > pos:
            chunk = text[pos:m.start()]
            if highlight:
                _add_highlighted_runs(paragraph, chunk, bold=False, italic=False)
            else:
                paragraph.add_run(chunk)
        stars = len(m.group(1))
        bold, italic = (stars >= 2), (stars in (1, 3))
        chunk = m.group(2)
        if highlight:
            _add_highlighted_runs(paragraph, chunk, bold=bold, italic=italic)
        else:
            run = paragraph.add_run(chunk)
            run.bold, run.italic = bold, italic
        pos = m.end()
    if pos < len(text):
        chunk = text[pos:]
        if highlight:
            _add_highlighted_runs(paragraph, chunk, bold=False, italic=False)
        else:
            paragraph.add_run(chunk)


def _docx_article(doc, art: dict, s: dict):
    if s.get("_no_text"):
        return
    sent = s.get("sentiment") or 0
    byline = _resolve_byline(art, s)
    p = doc.add_paragraph()
    run = p.add_run(f"{art['source']}  ")
    run.bold = True
    run.font.size = Pt(11)
    if art.get("link"):
        _add_hyperlink(p, art["title"], art["link"])
    else:
        run = p.add_run(art["title"])
        run.bold = True
    run = p.add_run(f"  [{sent:+.2f}]")
    run.font.size = Pt(9)
    run.font.color.rgb = _sentiment_color(sent)
    if art.get("_search_keyword"):
        run = p.add_run(f"  ({art['_search_keyword']})")
        run.font.size = Pt(8)
        run.font.color.rgb = RGBColor(0x99, 0x99, 0x99)
    if byline:
        p = doc.add_paragraph()
        run = p.add_run(byline)
        run.font.size = Pt(10)
        run.font.color.rgb = RGBColor(0x55, 0x55, 0x55)
    for bullet in _str_list(s.get("bullets")):
        p = doc.add_paragraph(style="List Bullet")
        _add_markdown_runs(p, bullet, highlight=True)
    if art.get("_additional_coverage"):
        p = doc.add_paragraph(style="List Bullet")
        run = p.add_run("ADDITIONAL COVERAGE:")
        run.bold = True
        run.font.size = Pt(9)
        for cov in art["_additional_coverage"]:
            p = doc.add_paragraph(style="List Bullet 2")
            run = p.add_run(f"{cov['source']}: ")
            run.bold = True
            run.font.size = Pt(9)
            if cov.get("link"):
                _add_hyperlink(p, cov["title"], cov["link"])
            else:
                p.add_run(cov["title"])
    doc.add_paragraph()


def _docx_headline_list(doc, articles: list[dict]):
    for art in articles:
        p = doc.add_paragraph(style="List Bullet")
        run = p.add_run(f"{art['source']}: ")
        run.bold = True
        if art.get("link"):
            _add_hyperlink(p, art["title"], art["link"])
        else:
            p.add_run(art["title"])
        if art.get("_search_keyword"):
            run = p.add_run(f"  ({art['_search_keyword']})")
            run.font.size = Pt(8)
            run.font.color.rgb = RGBColor(0x99, 0x99, 0x99)
        if art.get("_additional_coverage"):
            for cov in art["_additional_coverage"]:
                p = doc.add_paragraph(style="List Bullet 2")
                run = p.add_run(f"{cov['source']}: ")
                run.bold = True
                run.font.size = Pt(9)
                if cov.get("link"):
                    _add_hyperlink(p, cov["title"], cov["link"])
                else:
                    p.add_run(cov["title"])
            run.font.color.rgb = RGBColor(0x77, 0x77, 0x77)


def _add_docx_section_header(doc, text: str):
    p = doc.add_paragraph()
    run = p.add_run(text)
    run.bold = True
    run.font.size = Pt(10)
    run.underline = True


def format_docx(section_results: dict, overall_score: float, overall_summary: str, path: str):
    now = datetime.now()
    date_str = now.strftime("%m/%d/%y")

    doc = Document()
    style = doc.styles["Normal"]
    style.font.name = "Calibri"
    style.font.size = Pt(11)

    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run("GOVERNOR WES MOORE PRESS CLIPS")
    run.bold = True
    run.font.size = Pt(10)
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run(date_str)
    run.bold = True
    run.font.size = Pt(10)
    doc.add_paragraph()

    p = doc.add_paragraph()
    run = p.add_run("Overall Sentiment: ")
    run.bold = True
    run = p.add_run(f"{overall_score:+.2f}")
    run.bold = True
    run.font.color.rgb = _sentiment_color(overall_score)

    p = doc.add_paragraph()
    p.style = doc.styles["Quote"]
    p.text = overall_summary
    doc.add_paragraph()

    for section_key, section_cfg in SECTIONS.items():
        sr = section_results.get(section_key)
        if not sr or not sr["articles"]:
            continue

        _add_docx_section_header(doc, section_cfg["title"])

        max_display = section_cfg.get("max_display", len(sr["articles"]))
        if section_cfg["analyze"]:
            analyzed = sr.get("analyzed", [])
            for art, s in list(zip(sr["articles"], analyzed))[:max_display]:
                _docx_article(doc, art, s)
        else:
            _docx_headline_list(doc, sr["articles"][:max_display])
            doc.add_paragraph()

    doc.save(path)


# ── Google Drive upload ─────────────────────────────────────────────────────


def get_google_drive_service():
    creds = None
    if TOKEN_FILE.exists():
        creds = Credentials.from_authorized_user_file(str(TOKEN_FILE), SCOPES)
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())
            except Exception:
                creds = None
        if not creds:
            try:
                import google.auth
                creds, _ = google.auth.default(scopes=SCOPES)
            except Exception:
                if Path(CLIENT_SECRET_FILE).exists():
                    flow = InstalledAppFlow.from_client_secrets_file(CLIENT_SECRET_FILE, SCOPES)
                    creds = flow.run_local_server(port=0)
                    with open(TOKEN_FILE, "w") as token:
                        token.write(creds.to_json())
                else:
                    raise Exception("No valid credentials found (ADC or client secret).")
    return build("drive", "v3", credentials=creds)


def get_or_create_monthly_folder(service):
    now = datetime.now()
    target_name = now.strftime("%B %Y")
    try:
        query = f"'{DRIVE_FOLDER_ID}' in parents and mimeType = 'application/vnd.google-apps.folder' and trashed = false"
        results = service.files().list(
            q=query, fields="files(id, name)",
            supportsAllDrives=True, includeItemsFromAllDrives=True,
        ).execute()
        for f in results.get("files", []):
            if f["name"].strip().lower() == target_name.lower():
                return f["id"]
    except Exception as e:
        log(f"Warning: Error searching for folder: {e}")
    file_metadata = {
        "name": target_name,
        "mimeType": "application/vnd.google-apps.folder",
        "parents": [DRIVE_FOLDER_ID],
    }
    file = service.files().create(body=file_metadata, fields="id", supportsAllDrives=True).execute()
    return file.get("id")


def upload_to_google_drive(file_path: str, name: str = None, mime_type: str = None):
    try:
        service = get_google_drive_service()
        parent_id = get_or_create_monthly_folder(service)
        is_docx = file_path.lower().endswith(".docx")
        default_name = datetime.now().strftime("%m/%d/%Y") + " GOVERNOR WES MOORE PRESS CLIPS"
        if not is_docx:
            default_name += " INFOGRAPHIC"
        file_metadata = {"name": name or default_name, "parents": [parent_id]}
        if is_docx:
            file_metadata["mimeType"] = "application/vnd.google-apps.document"
            media_mime = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        else:
            media_mime = mime_type or "image/jpeg"
        media = MediaFileUpload(file_path, mimetype=media_mime)
        file = service.files().create(body=file_metadata, media_body=media, fields="id, webViewLink").execute()
        log(f"Successfully uploaded to Google Drive: {file.get('webViewLink')}")
    except Exception as e:
        log(f"Failed to upload {file_path} to Google Drive: {e}")


# ── Infographic ─────────────────────────────────────────────────────────────


async def generate_infographic(section_results: dict, overall_score: float, overall_summary: str, path: str):
    priority_sr = section_results.get("priority", {})
    other_sr = section_results.get("other_moore", {})
    p_titles = [a["title"] for a in priority_sr.get("articles", [])[:5]]
    o_titles = [a["title"] for a in other_sr.get("articles", [])[:5]]

    prompt = textwrap.dedent(f"""\
        Create a high-fidelity executive media dashboard infographic for 'Governor Wes Moore Press Clips'.

        DATA TO RENDER:
        - Report Date: {datetime.now().strftime("%B %d, %Y")}
        - Sentiment Index: {overall_score:+.2f} (Render as a prominent status gauge or meter that visually aligns with the score)
        - Executive Summary: {overall_summary} (Use high-contrast sans-serif typography with generous line spacing)

        PRIMARY CONTENT BLOCKS:
        1. 'Priority Mentions': Render these key headlines as distinct cards with sentiment indicators: {"; ".join(p_titles)}
        2. 'Secondary Mentions': Populate the right-hand column with these 4-5 distinct minor news items to ensure a balanced, information-dense layout: {"; ".join(o_titles)}

        VISUAL DIRECTION:
        - Style: Professional corporate aesthetic, clean lines, no placeholder bars or empty columns.
        - Typography: High-contrast sans-serif (like Helvetica). Body text must be legible and at least 10pt equivalent. Use dark gray (#333) for body text.
        - Palette: Deep navy blue and stark white background. Accent highlights in emerald green for positive sentiment and crimson red for negative sentiment.
        - Layout: Modern grid-based dashboard. Ensure logical data visualization: negative scores must have downward-trending charts or red color-coding.
    """)

    log("Generating infographic via gemini-3-pro-image-preview...")
    client = genai.Client(api_key=os.environ.get("GEMINI_API_KEY"))
    try:
        response = await client.aio.models.generate_content(model='gemini-3-pro-image-preview', contents=prompt)
        for part in response.candidates[0].content.parts:
            if part.inline_data:
                with open(path, "wb") as f:
                    f.write(part.inline_data.data)
                log(f"Infographic saved to {path}")
                return path
    except Exception as e:
        log(f"Failed to generate infographic: {e}")
    return None


# ── Article cache ───────────────────────────────────────────────────────────

CACHE_DIR = Path(__file__).parent / ".cache"


def _cache_path(source_name: str, section_key: str) -> Path:
    date_str = datetime.now().strftime("%Y-%m-%d")
    return CACHE_DIR / f"{source_name}_{section_key}_{date_str}.json"


def _load_cache(source_name: str, section_key: str) -> list[dict] | None:
    path = _cache_path(source_name, section_key)
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return None


def _save_cache(source_name: str, section_key: str, articles: list[dict]):
    CACHE_DIR.mkdir(exist_ok=True)
    path = _cache_path(source_name, section_key)
    path.write_text(json.dumps(articles, ensure_ascii=False), encoding="utf-8")


def clear_cache(source_name: str = None):
    """Remove today's cache files. If source_name is given, only that source."""
    if not CACHE_DIR.exists():
        return
    date_str = datetime.now().strftime("%Y-%m-%d")
    for path in CACHE_DIR.glob(f"*_{date_str}.json"):
        if source_name is None or path.name.startswith(f"{source_name}_"):
            path.unlink()
            log(f"  Cleared cache: {path.name}")


# ── Pipeline ────────────────────────────────────────────────────────────────


async def run_pipeline(
    source_name: str,
    fetch_articles_fn,
    use_gemini: bool = False,
    infographic: bool = False,
    debug: bool = False,
    vader: bool = False,
):
    model_name = 'Gemini' if use_gemini else 'Haiku'
    log(f"\n--- Running Pipeline: {source_name} + {model_name}{' (debug)' if debug else ''} ---")

    if debug:
        debug_keys = ["priority", "national_local", "agencies"]
        sections_to_run = {k: SECTIONS[k] for k in debug_keys if k in SECTIONS}
    else:
        sections_to_run = SECTIONS

    section_results: dict = {}
    all_sentiments: list[float] = []
    all_summaries: list[str] = []

    for section_key, section_cfg in sections_to_run.items():
        title = section_cfg["title"]
        keywords = section_cfg["keywords"][:3] if debug else section_cfg["keywords"]
        max_results = 5 if debug else section_cfg["max_results"]

        cached = None if debug else _load_cache(source_name, section_key)
        if cached is not None:
            log(f"\n[{title}] Using cached {len(cached)} articles")
            articles = cached
        else:
            log(f"\n[{title}] Fetching {len(keywords)} keyword groups...")
            articles = fetch_articles_fn(keywords, max_results=max_results)
            if not debug:
                _save_cache(source_name, section_key, articles)

        if not articles:
            log(f"  [{title}] No articles found")
            section_results[section_key] = {"articles": []}
            continue
        before_dedup = len(articles)
        articles = _dedup_articles(articles)
        if len(articles) < before_dedup:
            log(f"  [{title}] {before_dedup} articles, {before_dedup - len(articles)} duplicates merged")
        else:
            log(f"  [{title}] {len(articles)} articles")

        if section_cfg["analyze"]:
            needs_text = any(not a.get("body") for a in articles)
            if needs_text:
                from sources.gnews import fetch_article_texts
                log(f"  [{title}] Fetching article content...")
                indexed = list(enumerate(articles))
                texts = await fetch_article_texts(indexed)
                for idx, text in texts.items():
                    articles[idx]["body"] = text

            log(f"  [{title}] Analyzing {len(articles)} articles via {model_name}...")
            analyzed = await analyze_articles(articles, use_gemini=use_gemini)

            if vader:
                apply_vader_sentiment(articles, analyzed)

            paired = [(art, a) for art, a in zip(articles, analyzed)
                      if a.get("relevance", 0) >= RELEVANCE_THRESHOLD]
            paired.sort(key=lambda p: p[1].get("relevance", 0), reverse=True)
            log(f"  [{title}] {len(paired)} relevant")

            if not paired:
                section_results[section_key] = {"articles": []}
                continue

            articles, analyzed = zip(*paired)
            section_results[section_key] = {"articles": list(articles), "analyzed": list(analyzed)}

            sentiments = [r["sentiment"] for r in analyzed
                          if r.get("sentiment") is not None and not r.get("_no_text")]
            all_sentiments.extend(sentiments)
            for r in analyzed:
                if r.get("bullets"):
                    all_summaries.append(r["bullets"][0])
        else:
            log(f"  [{title}] Screening relevance via {model_name}...")
            scores = await screen_relevance(articles, use_gemini=use_gemini)
            for art, score in zip(articles, scores):
                art["_relevance"] = score
            articles = [art for art in articles if art["_relevance"] >= RELEVANCE_THRESHOLD]
            articles.sort(key=lambda a: a["_relevance"], reverse=True)
            log(f"  [{title}] {len(articles)} relevant")

            if not articles:
                section_results[section_key] = {"articles": []}
                continue
            section_results[section_key] = {"articles": articles}

    # Compute overall sentiment and summary across all analyzed sections
    overall_score = round(sum(all_sentiments) / len(all_sentiments), 2) if all_sentiments else 0

    summary_prompt = textwrap.dedent(f"""\
        You are a media analyst for Maryland Governor Wes Moore.
        Below are the lead bullets from today's press clips. Write a strict 2-sentence
        overall summary of today's coverage.
        - Sentence 1 MUST summarize the day's dominant positive narrative or policy wins.
        - Sentence 2 MUST summarize the day's dominant challenge, scrutiny, or negative narrative.

        The overall sentiment score is {overall_score:.2f}. Ensure your summary reflects this.

        Respond with ONLY a JSON object:
        {{"overall_summary": "..."}}

        {chr(10).join(f'- {s}' for s in all_summaries[:15])}
    """)
    try:
        summary_result = await _call_llm(summary_prompt, 512, use_gemini=use_gemini)
        overall_summary = summary_result.get("overall_summary", "")
    except Exception:
        overall_summary = ""

    # Build labels from active flags
    parts = [source_name, "gemini" if use_gemini else "haiku"]
    if debug:
        parts.append("debug")
    if vader:
        parts.append("vader")
    file_suffix = "_".join(parts)
    display_parts = [source_name.replace("_", " ").title(), "Gemini" if use_gemini else "Haiku"]
    if debug:
        display_parts.append("Debug")
    if vader:
        display_parts.append("VADER")
    display_label = ", ".join(display_parts)

    # Generate outputs
    image_path = None
    if infographic:
        image_path = f"daily_report_{file_suffix}.jpg"
        await generate_infographic(section_results, overall_score, overall_summary, image_path)

    report = format_report(section_results, overall_score, overall_summary, source_label=display_label)

    md_file = f"daily_report_{file_suffix}.md"
    docx_file = f"daily_report_{file_suffix}.docx"

    with open(md_file, "w", encoding="utf-8") as f:
        f.write(report)
    log(f"Saved to {md_file}")

    try:
        format_docx(section_results, overall_score, overall_summary, docx_file)
        log(f"Saved to {docx_file}")
    except PermissionError:
        log(f"Could not write {docx_file} — is it open in Word?")

    return report, docx_file, image_path, display_label


async def main():
    import argparse
    parser = argparse.ArgumentParser(description="Daily press clips pipeline")
    parser.add_argument("--source", choices=["gnews", "newsapiai", "discoveryengine"], default="gnews")
    parser.add_argument("--model", choices=["gemini", "haiku"], default="gemini")
    parser.add_argument("--infographic", action="store_true", help="Generate an infographic via Gemini image model")
    parser.add_argument("--vader", action="store_true", help="Use VADER sentiment scores instead of LLM scores")
    parser.add_argument("--clear-cache", action="store_true", help="Clear today's article cache before running")
    parser.add_argument("--debug", action="store_true", help="Run subset of sections with 3 keywords, 5 max results")
    parser.add_argument("--compare", action="store_true", help="Run both LLM models side-by-side")
    args = parser.parse_args()

    source_name = args.source
    use_gemini = args.model == "gemini"
    flags = [f for f in ["debug" if args.debug else "", "vader" if args.vader else ""] if f]
    log(f"Source: {source_name}, Model: {args.model}{(', ' + ', '.join(flags)) if flags else ''}")

    if args.clear_cache:
        log("Clearing today's article cache...")
        clear_cache(source_name)

    if source_name == "gnews":
        from sources.gnews import fetch_articles
    elif source_name == "newsapiai":
        from sources.newsapiai import fetch_articles
    else:
        from sources.discoveryengine import fetch_articles

    def _drive_name(label: str, infographic: bool = False) -> str:
        suffix = " INFOGRAPHIC" if infographic else ""
        return f"{datetime.now().strftime('%m/%d/%Y')} GOVERNOR WES MOORE PRESS CLIPS ({label}){suffix}"

    if args.compare:
        log("COMPARE MODE: Running both Haiku and Gemini.")
        await run_pipeline(source_name, fetch_articles, use_gemini=False, infographic=args.infographic, debug=args.debug, vader=args.vader)
        _, docx_file, image_path, label = await run_pipeline(source_name, fetch_articles, use_gemini=True, infographic=args.infographic, debug=args.debug, vader=args.vader)
        upload_to_google_drive(docx_file, name=_drive_name(label))
        if image_path:
            upload_to_google_drive(image_path, name=_drive_name(label, infographic=True))
    else:
        report, docx_file, image_path, label = await run_pipeline(
            source_name, fetch_articles, use_gemini=use_gemini, infographic=args.infographic, debug=args.debug, vader=args.vader,
        )
        print(report, flush=True)
        log(f"Uploading {docx_file} to Google Drive...")
        upload_to_google_drive(docx_file, name=_drive_name(label))
        if image_path:
            log(f"Uploading infographic {image_path} to Google Drive...")
            upload_to_google_drive(image_path, name=_drive_name(label, infographic=True))


if __name__ == "__main__":
    asyncio.run(main())
