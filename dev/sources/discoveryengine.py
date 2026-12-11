"""Google Cloud Discovery Engine source: fetch articles via Vertex AI Search."""

import os
import sys
from datetime import datetime, timedelta

from google.cloud import discoveryengine_v1 as discoveryengine

# Configuration
_PROJECT_ID = os.environ.get("GCP_PROJECT_ID", "YOUR_GCP_PROJECT_ID")
_LOCATION = "global"
_COLLECTION_ID = "default_collection"
_ENGINE_ID = "maryland-news-search-engine"
_SERVING_CONFIG_ID = "default_search"


def _log(msg: str):
    print(msg, file=sys.stderr, flush=True)


def fetch_articles(keywords: list[str], max_results: int = 50) -> list[dict]:
    """Fetch articles from Google Cloud Discovery Engine, one query per keyword.

    Each article is tagged with '_search_keyword' indicating which keyword
    triggered it. Deduplicates by title; first keyword wins.
    """
    client = discoveryengine.SearchServiceClient()
    serving_config = (
        f"projects/{_PROJECT_ID}/locations/{_LOCATION}/collections/{_COLLECTION_ID}"
        f"/engines/{_ENGINE_ID}/servingConfigs/{_SERVING_CONFIG_ID}"
    )

    yesterday = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d")

    articles: list[dict] = []
    seen_titles: set[str] = set()

    for kw in keywords:
        _log(f"  discoveryengine: fetching '{kw}'...")

        # Construct query with date filter
        full_query = f"{kw} after:{yesterday}"

        request = discoveryengine.SearchRequest(
            serving_config=serving_config,
            query=full_query,
            page_size=min(max_results, 100),
            order_by="date desc",
        )

        try:
            response = client.search(request)
            for result in response.results:
                doc = result.document
                data = dict(doc.derived_struct_data)

                # Metadata extraction
                pagemap = data.get("pagemap", {})
                metatags = pagemap.get("metatags", [{}])[0]

                title = metatags.get("og:title") or data.get("title") or "No title"
                link = data.get("link", "")

                # Snippet for body
                snippets = data.get("snippets", [])
                snippet = snippets[0].get("htmlSnippet", "") if snippets else ""
                clean_snippet = (
                    snippet.replace("<b>", "")
                    .replace("</b>", "")
                    .replace("&nbsp;", " ")
                    .replace("&#39;", "'")
                )

                # Source extraction
                source = (
                    metatags.get("og:site_name")
                    or data.get("source")
                    or (link.split("/")[2] if link and "//" in link else "Unknown")
                )

                # Date extraction
                time_str = "No date"
                date_candidates = [
                    metatags.get("article:published_time"),
                    metatags.get("article:modified_time"),
                    metatags.get("og:pubdate"),
                    metatags.get("pubdate"),
                    metatags.get("publishdate"),
                    metatags.get("datepublished"),
                    metatags.get("date"),
                    metatags.get("modified_date"),
                    metatags.get("og:updated_time"),
                    metatags.get("last-modified"),
                    data.get("date"),
                ]
                for candidate in date_candidates:
                    if candidate:
                        time_str = str(candidate)
                        break

                key = title.lower().strip()
                if key in seen_titles:
                    continue
                seen_titles.add(key)

                articles.append({
                    "source": source,
                    "title": title,
                    "link": link,
                    "time": time_str,
                    "body": clean_snippet,
                    "_search_keyword": kw,
                })

                if len(articles) >= max_results:
                    break

        except Exception as e:
            _log(f"  discoveryengine error for '{kw}': {e}")

    _log(f"  discoveryengine: {len(articles)} articles from {len(keywords)} queries")
    return articles
