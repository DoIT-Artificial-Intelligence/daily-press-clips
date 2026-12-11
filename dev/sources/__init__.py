"""
News source modules for daily_clips.

Each source module must expose:
    fetch_articles(keywords: list[str], max_results: int) -> list[dict]

Returns a deduplicated list of article dicts with keys:
    source, title, link, time, and optionally body.
"""
