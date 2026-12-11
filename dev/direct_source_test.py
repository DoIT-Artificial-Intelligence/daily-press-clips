#!/usr/bin/env -S uv run
# /// script
# requires-python = ">=3.12"
# dependencies = [
#     "eventregistry>=9.1.0",
# ]
# ///
import os
from eventregistry import EventRegistry, QueryArticlesIter, QueryItems

api_key = os.environ.get("NEWSAPIAI_API_KEY")
er = EventRegistry(apiKey=api_key)

def try_source_search(domain):
    print(f"\n--- Trying direct sourceUri search for: '{domain}' ---")
    q = QueryArticlesIter(sourceUri=domain)
    count = 0
    for art in q.execQuery(er, sortBy="date", maxItems=3):
        print(f"  - {art['source']['title']}: {art['title']}")
        count += 1
    if count == 0:
        print("  No articles found for this domain.")

try_source_search("democraticgovernors.org")
try_source_search("nga.org")
