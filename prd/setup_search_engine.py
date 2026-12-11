import os
import time
from google.cloud import discoveryengine_v1 as discoveryengine
from google.api_core.exceptions import AlreadyExists

project_id = os.environ.get("GCP_PROJECT_ID", "YOUR_GCP_PROJECT_ID")
location = "global"
collection_id = "default_collection"
data_store_id = "maryland-news-search-ds"
engine_id = "maryland-news-search-engine"

websites = [
    "washingtonpost.com",
    "baltimoresun.com",
    "thebanner.com",
    "baltimorefishbowl.com",
    "marylandmatters.org",
    "foxbaltimore.com",
    "cbsnews.com/baltimore",
    "thedailyrecord.com",
    "capitalgazette.com",
    "wbaltv.com",
    "nottinghammd.com",
    "fredericknewspost.com",
    "thebaynet.com",
    "baltimorebrew.com",
    "mocoshow.com",
    "wsj.com",
    "thehill.com",
    "politico.com",
    "punchbowl.news",
    "usatoday.com",
    "npr.org",
    "bloomberg.com",
    "nbcnews.com",
    "abcnews.com",
    "cbsnews.com",
    "reuters.com",
    "axios.com",
    "breitbart.com",
    "apnews.com",
    "afro.com",
    "binnews.com",
    "semafor.com"
]

def setup_search():
    # 1. Create Data Store
    ds_client = discoveryengine.DataStoreServiceClient()
    parent = f"projects/{project_id}/locations/{location}/collections/{collection_id}"
    
    data_store = discoveryengine.DataStore(
        display_name="Maryland News Search Data Store",
        industry_vertical=discoveryengine.IndustryVertical.GENERIC,
        content_config=discoveryengine.DataStore.ContentConfig.PUBLIC_WEBSITE,
        solution_types=[discoveryengine.SolutionType.SOLUTION_TYPE_SEARCH],
    )

    print(f"Creating Data Store: {data_store_id}...")
    try:
        operation = ds_client.create_data_store(
            parent=parent,
            data_store=data_store,
            data_store_id=data_store_id,
        )
        operation.result()
        print("Data Store created successfully.")
    except AlreadyExists:
        print("Data Store already exists.")

    # 2. Add Target Sites
    sse_client = discoveryengine.SiteSearchEngineServiceClient()
    sse_parent = f"{parent}/dataStores/{data_store_id}/siteSearchEngine"
    
    print("Adding target sites...")
    for site in websites:
        target_site = discoveryengine.TargetSite(
            provided_uri_pattern=f"{site}/*",
            type_=discoveryengine.TargetSite.Type.INCLUDE
        )
        try:
            op = sse_client.create_target_site(
                parent=sse_parent,
                target_site=target_site
            )
            # We don't necessarily need to wait for each one if there are many, 
            # but let's wait a bit to avoid overwhelming if needed.
            # op.result() 
            print(f"Added: {site}")
        except AlreadyExists:
            print(f"Site already exists: {site}")
        except Exception as e:
            print(f"Error adding {site}: {e}")

    # 3. Create Engine
    engine_client = discoveryengine.EngineServiceClient()
    
    engine = discoveryengine.Engine(
        display_name="Maryland News Search",
        solution_type=discoveryengine.SolutionType.SOLUTION_TYPE_SEARCH,
        data_store_ids=[data_store_id],
        search_engine_config=discoveryengine.Engine.SearchEngineConfig(
            search_tier=discoveryengine.SearchTier.SEARCH_TIER_ENTERPRISE,
            search_add_ons=[discoveryengine.SearchAddOn.SEARCH_ADD_ON_LLM]
        )
    )

    print(f"Creating Engine: {engine_id}...")
    try:
        operation = engine_client.create_engine(
            parent=parent,
            engine=engine,
            engine_id=engine_id,
        )
        operation.result()
        print("Engine created successfully.")
    except AlreadyExists:
        print("Engine already exists.")

if __name__ == "__main__":
    setup_search()
