# /// script
# dependencies = [
#   "google-cloud-discoveryengine",
#   "google-api-python-client",
#   "google-auth",
#   "tzdata",
# ]
# ///

import datetime
import os
from zoneinfo import ZoneInfo
import re
import google.auth
from google.cloud import discoveryengine_v1 as discoveryengine
from googleapiclient.discovery import build

project_id = os.environ.get("GCP_PROJECT_ID", "YOUR_GCP_PROJECT_ID")
location = "global"
collection_id = "default_collection"
engine_id = "maryland-news-search-engine"
serving_config_id = "default_search"
folder_id = os.environ.get("DRIVE_FOLDER_ID", "YOUR_DRIVE_FOLDER_ID")

def search_news(query, filter_date=None):
    client = discoveryengine.SearchServiceClient()
    serving_config = f"projects/{project_id}/locations/{location}/collections/{collection_id}/engines/{engine_id}/servingConfigs/{serving_config_id}"
    
    full_query = query
    if filter_date:
        full_query = f"{query} after:{filter_date}"
    
    request = discoveryengine.SearchRequest(
        serving_config=serving_config,
        query=full_query,
        page_size=50,
        order_by="date desc",
        content_search_spec=discoveryengine.SearchRequest.ContentSearchSpec(
            snippet_spec=discoveryengine.SearchRequest.ContentSearchSpec.SnippetSpec(
                return_snippet=True
            ),
            extractive_content_spec=discoveryengine.SearchRequest.ContentSearchSpec.ExtractiveContentSpec(
                max_extractive_answer_count=1,
                max_extractive_segment_count=3
            )
        )
    )
    
    header = f"Searching for: '{full_query}' with order_by='date desc'..."
    print(header)
    
    articles = []
    try:
        response = client.search(request)
        for result in response.results:
            doc = result.document
            data = dict(doc.derived_struct_data)
            pagemap = data.get('pagemap', {})
            metatags = pagemap.get('metatags', [{}])[0]
            
            title = metatags.get('og:title') or data.get('title')
            link = data.get('link')
            
            # Source Extraction
            source = metatags.get('og:site_name') or metatags.get('site_name') or ""
            if not source and link:
                from urllib.parse import urlparse
                source = urlparse(link).netloc.replace('www.', '')
            
            # Author Extraction
            author = metatags.get('article:author') or metatags.get('author') or data.get('author') or ""
            
            # Context Extraction (Extractive Segments vs Snippet)
            extractive_segments = data.get('extractive_segments', [])
            snippets_list = []
            
            if extractive_segments:
                for segment in extractive_segments:
                    snippets_list.append(segment.get('content', ''))
            else:
                snippets = data.get('snippets', [])
                if snippets:
                    snippets_list.append(snippets[0].get('htmlSnippet', ''))
            
            clean_snippets = []
            for raw_s in snippets_list:
                s = raw_s.replace('<b>', '').replace('</b>', '').replace('&nbsp;', ' ').replace('&#39;', "'").replace('<br>', '\n')
                s = re.sub('<[^<]+?>', '', s).strip()
                if s:
                    clean_snippets.append(s)
            
            if not clean_snippets:
                clean_snippets = ["No context available."]
            
            date = "No date"
            date_candidates = [
                metatags.get('article:published_time'), metatags.get('article:modified_time'),
                metatags.get('og:pubdate'), metatags.get('pubdate'),
                metatags.get('publishdate'), metatags.get('datepublished'),
                metatags.get('date'), metatags.get('modified_date'),
                metatags.get('og:updated_time'), metatags.get('last-modified'), data.get('date')
            ]
            for candidate in date_candidates:
                if candidate:
                    date = candidate
                    break
            
            # Extract relative time from the first snippet if it exists
            relative_time = ""
            first_s = clean_snippets[0]
            if " ... " in first_s:
                parts = first_s.split(" ... ", 1)
                if any(char.isdigit() for char in parts[0]) or "ago" in parts[0].lower():
                    relative_time = parts[0].strip()
                    clean_snippets[0] = parts[1].strip()
            
            articles.append({
                'date': date,
                'relative_time': relative_time,
                'title': title,
                'link': link,
                'source': source,
                'author': author,
                'snippets': clean_snippets
            })
    except Exception as e:
        print(f"Error during search: {e}")
        
    return header, articles

def write_to_google_doc(header, articles, doc_title, folder_id):
    """Writes formatted content to a Google Doc."""
    scopes = ['https://www.googleapis.com/auth/drive', 'https://www.googleapis.com/auth/documents']
    # Use the default credentials directly, but request the Drive scopes
    credentials, _ = google.auth.default(scopes=scopes)
    
    drive_service = build('drive', 'v3', credentials=credentials)
    docs_service = build('docs', 'v1', credentials=credentials)
    
    # 1. Find or create doc
    query = f"name = '{doc_title}' and '{folder_id}' in parents and mimeType = 'application/vnd.google-apps.document' and trashed = false"
    results = drive_service.files().list(q=query, fields="files(id, name)", supportsAllDrives=True, includeItemsFromAllDrives=True).execute()
    files = results.get('files', [])
    document_id = files[0]['id'] if files else drive_service.files().create(body={'name': doc_title, 'mimeType': 'application/vnd.google-apps.document', 'parents': [folder_id]}, fields='id', supportsAllDrives=True).execute().get('id')
    
    # 2. Prepare content
    doc = docs_service.documents().get(documentId=document_id).execute()
    end_index = doc.get('body').get('content')[-1].get('endIndex')
    
    requests = []
    if end_index > 2:
        requests.append({'deleteContentRange': {'range': {'startIndex': 1, 'endIndex': end_index - 1}}})
    
    # Building requests in reverse order to keep indices stable, or using cumulative offsets.
    # Let's build the text first, then apply styles.
    now = datetime.datetime.now(ZoneInfo("America/New_York")).strftime("%Y-%m-%d %H:%M:%S EST")
    runtime_line = f"Run time: {now}\n"
    full_text = f"{header}\n{runtime_line}\n"
    style_ranges = [{'start': 1, 'end': 1 + len(header), 'italic': True}]
    
    current_pos = len(full_text) + 1
    for i, art in enumerate(articles, 1):
        # Title (Bold, Numbered)
        title_line = f"{i}. {art['title']}\n"
        full_text += title_line
        style_ranges.append({'start': current_pos, 'end': current_pos + len(title_line), 'bold': True})
        current_pos += len(title_line)
        
        # Source | Date | Relative Time (Italics)
        meta_parts = []
        if art['source']: meta_parts.append(art['source'])
        if art['date'] != "No date": meta_parts.append(art['date'])
        if art['relative_time']: meta_parts.append(art['relative_time'])
        
        meta_line = " | ".join(meta_parts) + "\n"
        full_text += meta_line
        style_ranges.append({'start': current_pos, 'end': current_pos + len(meta_line), 'italic': True})
        current_pos += len(meta_line)
        
        # Author (Italics)
        if art['author']:
            author_line = f"Author: {art['author']}\n"
            full_text += author_line
            style_ranges.append({'start': current_pos, 'end': current_pos + len(author_line), 'italic': True})
            current_pos += len(author_line)
        
        # URL
        url_line = f"{art['link']}\n"
        full_text += url_line
        style_ranges.append({'start': current_pos, 'end': current_pos + len(url_line), 'link': art['link']})
        current_pos += len(url_line)
        
        # Snippets/Context as Bullets
        for snippet in art['snippets']:
            snippet_line = f"{snippet}\n"
            full_text += snippet_line
            style_ranges.append({
                'start': current_pos,
                'end': current_pos + len(snippet_line),
                'bullet': True
            })
            current_pos += len(snippet_line)
        
        # Spacing between entries
        sep = "\n"
        full_text += sep
        current_pos += len(sep)

    requests.append({'insertText': {'location': {'index': 1}, 'text': full_text}})
    
    # 3. Find mentions to highlight
    highlight_pattern = re.compile(r"Maryland Department of Information Technology|Maryland Department of IT|DoIT", re.IGNORECASE)
    for match in highlight_pattern.finditer(full_text):
        style_ranges.append({
            'start': match.start() + 1,
            'end': match.end() + 1,
            'highlight': True
        })

    # Reset all styles for the new content range
    requests.append({
        'updateTextStyle': {
            'range': {'startIndex': 1, 'endIndex': current_pos},
            'textStyle': {'bold': False, 'italic': False, 'underline': False, 'foregroundColor': {'color': {'rgbColor': {'red': 0, 'green': 0, 'blue': 0}}}},
            'fields': 'bold,italic,underline,foregroundColor'
        }
    })
    
    for sr in style_ranges:
        if sr.get('bullet'):
            requests.append({
                'createParagraphBullets': {
                    'range': {'startIndex': sr['start'], 'endIndex': sr['end']},
                    'bulletPreset': 'BULLET_DISC_CIRCLE_SQUARE'
                }
            })
            continue

        text_style = {}
        if sr.get('bold'): text_style['bold'] = True
        if sr.get('italic'): text_style['italic'] = True
        if sr.get('link'): text_style['link'] = {'url': sr['link']}
        if sr.get('highlight'): text_style['backgroundColor'] = {'color': {'rgbColor': {'red': 1, 'green': 1, 'blue': 0}}}
        
        if text_style:
            requests.append({
                'updateTextStyle': {
                    'range': {'startIndex': sr['start'], 'endIndex': sr['end']},
                    'textStyle': text_style,
                    'fields': ','.join(text_style.keys())
                }
            })

    # 4. Set document to pageless mode
    requests.append({
        'updateDocumentStyle': {
            'documentStyle': {
                'documentFormat': {
                    'documentMode': 'PAGELESS'
                }
            },
            'fields': 'documentFormat.documentMode'
        }
    })

    docs_service.documents().batchUpdate(documentId=document_id, body={'requests': requests}).execute()
    print("Formatted document updated successfully.")

if __name__ == "__main__":
    last_week = datetime.datetime.now(ZoneInfo("America/New_York")) - datetime.timedelta(days=7)
    date_str = last_week.strftime("%Y-%m-%d")
    header, articles = search_news("maryland department of information technology", filter_date=date_str)
    doc_title = f"{date_str} doit press query"
    write_to_google_doc(header, articles, doc_title, folder_id)
