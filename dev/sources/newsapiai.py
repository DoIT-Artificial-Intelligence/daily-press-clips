"""NewsAPI.ai (Event Registry) source: fetch articles via structured API."""

import os
import sys
from datetime import datetime, timedelta
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

NEWS_API_AI_KEY = os.environ.get("NEWSAPIAI_API_KEY")


def _log(msg: str):
    print(msg, file=sys.stderr, flush=True)


def fetch_articles(keywords: list[str], max_results: int = 50) -> list[dict]:
    """Fetch articles from NewsAPI.ai, one query per keyword.

    Each article is tagged with '_search_keyword' indicating which keyword
    triggered it. Deduplicates by title; first keyword wins.
    """
    from eventregistry import EventRegistry, QueryArticlesIter, QueryItems

    if not NEWS_API_AI_KEY:
        _log("Error: NEWSAPIAI_API_KEY not found in environment.")
        return []

    er = EventRegistry(apiKey=NEWS_API_AI_KEY)
    yesterday = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d")

    articles: list[dict] = []
    seen_titles: set[str] = set()

    for kw in keywords:
        _log(f"  newsapiai: fetching '{kw}'...")

        if "+" in kw:
            parts = [p.strip() for p in kw.split("+") if p.strip()]
            kw_filter = QueryItems.AND(parts)
        else:
            kw_filter = kw

        q = QueryArticlesIter(
            keywords=kw_filter, lang="eng",
            dateStart=yesterday, dataType=["news", "blog"],
        )
        for art in q.execQuery(er, sortBy="date", maxItems=max_results):
            title = art.get("title", "")
            key = title.lower().strip()
            if key in seen_titles:
                continue
            seen_titles.add(key)
            articles.append({
                "source": art.get("source", {}).get("title", ""),
                "title": title,
                "link": art.get("url", ""),
                "time": art.get("dateTime", ""),
                "body": art.get("body", ""),
                "_search_keyword": kw,
            })

    _log(f"  newsapiai: {len(articles)} articles from {len(keywords)} queries")
    return articles
