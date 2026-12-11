#!/usr/bin/env -S uv run
# /// script
# requires-python = ">=3.12"
# dependencies = [
#     "eventregistry>=9.1.0",
# ]
# ///
import os
import sys
from eventregistry import EventRegistry

api_key = os.environ.get("NEWSAPIAI_API_KEY")
if not api_key:
    print("Error: NEWSAPIAI_API_KEY not found.")
    exit(1)

er = EventRegistry(apiKey=api_key)

def search_source(query):
    print(f"\nSearching for: '{query}'")
    print("-" * 40)
    # Search across news, blogs, and PR
    results = er.suggestNewsSources(query, dataType=["news", "blog", "pr"])
    if not results:
        print("  No matches found.")
        return

    for src in results[:5]: 
        print(f"  - Title: {src.get('title')}")
        print(f"    URI:   {src.get('uri')}")
        print()

# Check variations
search_source("democraticgovernors.org")
search_source("nga.org")
search_source("National Governors Association")
search_source("Democratic Governors Association")
