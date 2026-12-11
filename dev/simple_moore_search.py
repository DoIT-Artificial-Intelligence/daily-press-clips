#!/usr/bin/env -S uv run
# /// script
# requires-python = ">=3.12"
# dependencies = [
#     "eventregistry>=9.1.0",
# ]
# ///
import os
from datetime import datetime, timedelta
from eventregistry import EventRegistry, QueryArticlesIter, QueryItems

# Initialize the Event Registry client
api_key = os.environ.get("NEWSAPIAI_API_KEY")
if not api_key:
    print("Error: NEWSAPIAI_API_KEY not found.")
    exit(1)

er = EventRegistry(apiKey=api_key)

# 1. Resolve the "Concept URI" for Wes Moore
moore_uri = er.getConceptUri("Wes Moore")
print(f"Searching for articles about: Wes Moore ({moore_uri})")

# 2. Define the simple search query for the last 24 hours
# This will search across ALL sources in the Event Registry database
q = QueryArticlesIter(
    conceptUri=moore_uri,
    dateStart=(datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d"),
    dataType=["news", "blog"]
)

# 3. Execute the query and print the top 20 results
print("\nRecent Articles mentioning Governor Wes Moore (Past 24 Hours):")
print("-" * 70)
for art in q.execQuery(er, sortBy="date", maxItems=30):
    print(f"- {art['source']['title']}: {art['title']}")
    print(f"  Published: {art['date']} {art['time']}")
    print(f"  URL: {art['url']}\n")
