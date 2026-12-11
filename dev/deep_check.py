#!/usr/bin/env -S uv run
# /// script
# requires-python = ">=3.12"
# dependencies = [
#     "eventregistry>=9.1.0",
# ]
# ///
import os
from eventregistry import EventRegistry

api_key = os.environ.get("NEWSAPIAI_API_KEY")
er = EventRegistry(apiKey=api_key)

def check_everything(query):
    print(f"\n--- Checking: '{query}' ---")
    
    print("Concepts:")
    concepts = er.suggestConcepts(query)
    for c in concepts[:3]:
        print(f"  - {c['label']} ({c['uri']})")
        
    print("Sources:")
    sources = er.suggestNewsSources(query)
    for s in sources[:3]:
        print(f"  - {s['title']} ({s['uri']})")

check_everything("Democratic Governors Association")
check_everything("National Governors Association")
