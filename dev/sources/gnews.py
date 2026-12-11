"""Google News source: scrape headlines and fetch article text via tiered strategy."""

import base64
import os
import re
import sys
from urllib.parse import quote

import curl_cffi.requests as cffi_requests
import requests as std_requests
from bs4 import BeautifulSoup

_CF_ACCOUNT = os.environ.get("CLOUDFLARE_ACCOUNT_NUMBER", "")
_CF_KEY = os.environ.get("CLOUDFLARE_BROWSER_RENDERING_API_KEY", "")
_CF_CONTENT_URL = (
    f"https://api.cloudflare.com/client/v4/accounts/{_CF_ACCOUNT}"
    "/browser-rendering/content"
)
_CF_HEADERS = {
    "Authorization": f"Bearer {_CF_KEY}",
    "Content-Type": "application/json",
}


def _log(msg: str):
    print(msg, file=sys.stderr, flush=True)


# ── Google News parsing ─────────────────────────────────────────────────────


def _extract_url_from_jslog(jslog: str) -> str:
    parts = jslog.split(";")
    for part in parts:
        part = part.strip()
        if not part:
            continue
        for token in part.split():
            raw = re.sub(r"^\d+:", "", token)
            for padding in ("==", "=", ""):
                try:
                    decoded = base64.b64decode(raw + padding).decode("utf-8", errors="ignore")
                    urls = re.findall(r'https?://[^\s"\'<>\]]+', decoded)
                    for u in urls:
                        if any(skip in u for skip in ("google.com", "gstatic.com", "imgix.net")):
                            continue
                        if re.search(r'\.(jpg|jpeg|png|gif|svg|webp|ico)', u, re.IGNORECASE):
                            continue
                        return u
                except Exception:
                    continue
    return ""


def _parse_gnews_page(soup: BeautifulSoup, max_results: int = 50) -> list[dict]:
    articles = []
    seen_titles = set()

    containers = soup.find_all("div", class_="IFHyqb")
    if len(containers) < 3:
        containers = soup.find_all("div", attrs={"data-n-tid": True})

    for div in containers:
        source_el = div.find("div", class_="vr1PYe")
        source = source_el.get_text(strip=True) if source_el else ""

        title = ""
        for a in div.find_all("a", href=lambda h: h and h.startswith("./read/")):
            t = a.get_text(strip=True)
            if t and len(t) > 5:
                title = t
                break
        if not title:
            for a in div.find_all("a"):
                t = a.get_text(strip=True)
                if t and len(t) > 15 and t != source and t != "More":
                    title = t
                    break

        article_url = ""
        jslog = div.get("jslog", "")
        if jslog:
            article_url = _extract_url_from_jslog(jslog)
        if not article_url:
            for a in div.find_all("a", jslog=True):
                candidate = _extract_url_from_jslog(a.get("jslog", ""))
                if candidate:
                    article_url = candidate
                    break

        time_el = div.find("time")
        time_str = time_el.get("datetime", "") if time_el else ""

        if not title:
            continue
        title_key = title.lower().strip()
        if title_key in seen_titles:
            continue
        seen_titles.add(title_key)

        articles.append({
            "source": source,
            "title": title,
            "link": article_url,
            "time": time_str,
        })
        if len(articles) >= max_results:
            break

    return articles


def _build_keyword_url(keyword: str) -> str:
    """Build a Google News search URL. Handles '+' as boolean AND."""
    if "+" in keyword:
        parts = [p.strip() for p in keyword.split("+") if p.strip()]
        query = " ".join(f'"{p}"' for p in parts) + " when:1d"
    else:
        query = f'"{keyword}" when:1d'
    return f"https://news.google.com/search?q={quote(query)}&hl=en-US&gl=US&ceid=US%3Aen"


def _build_or_url(keywords: list[str]) -> str:
    """Build a Google News search URL with multiple keywords OR'd together."""
    quoted = [f'"{kw}"' for kw in keywords]
    query = " OR ".join(quoted) + " when:1d"
    return f"https://news.google.com/search?q={quote(query)}&hl=en-US&gl=US&ceid=US%3Aen"


# ── Tiered article text fetching ────────────────────────────────────────────


def _html_to_text(html: str) -> str:
    soup = BeautifulSoup(html, "lxml")
    for tag in soup(["script", "style", "nav", "footer", "header", "noscript",
                     "iframe", "aside", "form"]):
        tag.decompose()
    return soup.get_text(separator="\n", strip=True)


def _is_js_shell(html: str, visible_text: str) -> bool:
    return len(html.encode("utf-8")) > 20_000 and len(visible_text.split()) < 80


async def _playwright_fetch(urls: list[tuple[int, str]]) -> dict[int, str]:
    if not urls:
        return {}
    from playwright.async_api import async_playwright
    texts = {}
    _log(f"  Playwright: fetching {len(urls)} JS-rendered pages...")
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True)
        context = await browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
            ),
        )
        for orig_idx, url in urls:
            try:
                page = await context.new_page()
                await page.goto(url, wait_until="domcontentloaded", timeout=20_000)
                await page.wait_for_timeout(3000)
                html = await page.content()
                text = _html_to_text(html)
                if len(text.split()) >= 80:
                    texts[orig_idx] = text[:25000]
                await page.close()
            except Exception as e:
                _log(f"  Playwright failed for {url[:60]}: {e}")
        await browser.close()
    _log(f"  Playwright: got {len(texts)}/{len(urls)} articles")
    return texts


def _cloudflare_fetch(urls: list[tuple[int, str]]) -> dict[int, str]:
    if not urls or not _CF_ACCOUNT or not _CF_KEY:
        return {}
    texts = {}
    _log(f"  Cloudflare: fetching {len(urls)} pages via /content API...")
    for orig_idx, url in urls:
        for attempt in range(2):
            try:
                resp = std_requests.post(
                    _CF_CONTENT_URL,
                    headers=_CF_HEADERS,
                    json={"url": url},
                    timeout=30,
                )
                resp.raise_for_status()
                data = resp.json()
                if data.get("success"):
                    html = data.get("result", "")
                    text = _html_to_text(html)
                    if len(text.split()) >= 80:
                        texts[orig_idx] = text[:25000]
                break
            except Exception as e:
                if attempt == 0:
                    import time
                    time.sleep(3)
                else:
                    _log(f"  Cloudflare failed for {url[:60]}: {e}")
    _log(f"  Cloudflare: got {len(texts)}/{len(urls)} articles")
    return texts


async def fetch_article_texts(indexed_articles: list[tuple[int, dict]]) -> dict[int, str]:
    """Fetch article text via tiered approach: curl_cffi -> Playwright -> Cloudflare."""
    session = cffi_requests.Session(impersonate="chrome124")
    session.headers.update({
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
    })

    texts = {}
    js_shells = []

    for count, (orig_idx, art) in enumerate(indexed_articles, 1):
        url = art.get("link", "")
        if not url or re.search(r'\.(jpg|jpeg|png|gif|webp|ico)', url, re.IGNORECASE):
            continue
        try:
            resp = session.get(url, timeout=15, allow_redirects=True)
            if resp.status_code == 200 and "text/html" in resp.headers.get("Content-Type", ""):
                text = _html_to_text(resp.text)
                if _is_js_shell(resp.text, text):
                    js_shells.append((orig_idx, url))
                else:
                    texts[orig_idx] = text[:25000]
        except Exception:
            pass
        _log(f"  HTTP {len(texts)}/{count} ({len(js_shells)} need browser rendering)...")

    if js_shells:
        pw_texts = await _playwright_fetch(js_shells)
        for idx, text in pw_texts.items():
            texts[idx] = text

        still_missing = [(idx, url) for idx, url in js_shells if idx not in texts]
        if still_missing:
            cf_texts = _cloudflare_fetch(still_missing)
            for idx, text in cf_texts.items():
                texts[idx] = text

    return texts


# ── Public interface ────────────────────────────────────────────────────────


def fetch_articles(keywords: list[str], max_results: int = 50) -> list[dict]:
    """Scrape Google News for keyword mentions, one query per keyword.

    Each article is tagged with '_search_keyword' indicating which keyword
    triggered it. Deduplicates by title; first keyword wins.
    """
    session = cffi_requests.Session(impersonate="chrome124")

    articles: list[dict] = []
    seen_titles: set[str] = set()

    for kw in keywords:
        _log(f"  gnews: fetching '{kw}'...")
        url = _build_keyword_url(kw)
        resp = session.get(url, timeout=20)
        if resp.status_code != 200:
            _log(f"  gnews '{kw}': HTTP {resp.status_code}")
            continue
        soup = BeautifulSoup(resp.text, "lxml")
        for art in _parse_gnews_page(soup, max_results=max_results):
            key = art["title"].lower().strip()
            if key not in seen_titles:
                seen_titles.add(key)
                art["_search_keyword"] = kw
                articles.append(art)

    _log(f"  gnews: {len(articles)} articles from {len(keywords)} queries")
    return articles
