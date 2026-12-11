# Daily Press Clips

A daily automated press clips generator for state government communications teams (configured with Maryland examples).

This tool scrapes Google News for mentions of Governor Moore, analyzes the relevance and sentiment of the articles using Anthropic's Claude 3.5 Haiku model via AWS Bedrock, extracts key takeaways and quotes, and generates formatted reports in both Markdown and Microsoft Word formats.

## Prerequisites

1. **Install `uv`**: The project uses `uv` for fast, reproducible Python environment and dependency management.
   ```bash
   curl -LsSf https://astral.sh/uv/install.sh | sh
   ```

2. **Environment Variables**: Create a `.env` file in the `dev/` directory (or export in your shell / Cloud Run Job) with the required variables:
   ```env
   # GCP project ID and destination Google Drive folder ID
   GCP_PROJECT_ID="your-gcp-project-id"
   DRIVE_FOLDER_ID="your-google-drive-folder-id"

   # Used for Tier-3 fallback browser rendering
   CLOUDFLARE_ACCOUNT_NUMBER="your_account_number"
   CLOUDFLARE_BROWSER_RENDERING_API_KEY="your_api_key"
   ```
   *Note: Anthropic Bedrock credentials must also be configured in your environment (e.g., standard AWS credentials `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, and `AWS_REGION`).*

3. **Install Playwright Browsers**: 
   The script relies on Playwright for headless browser fetching of JavaScript-heavy sites. Before running the first time, install the required Chromium binary:
   ```bash
   uv run python -m playwright install chromium
   ```

## How to Run

The script is configured as a standalone `uv` script. It will automatically download the necessary dependencies and execute in an isolated environment.

### Basic Execution
Run with the default model (Claude 4.5 Haiku):
```bash
uv run dev/daily_clips_gnews.py
```

Run with Google Gemini 3 Flash:
```bash
USE_GEMINI=true uv run dev/daily_clips_gnews.py
```

### Comparison Mode
Run both models side-by-side on the exact same scraped data and body-text cache:
```bash
uv run dev/daily_clips_gnews.py --compare
```

### Judge Evaluation
After running in comparison mode, evaluate the results using LLM-as-a-judge (Gemini 3.1 Pro and Claude 4.7 Opus):
```bash
uv run dev/llm_judge.py
```

## How It Works

The script operates in a multi-stage pipeline:

1. **Scraping Google News**:
   - Uses `curl_cffi` (impersonating Chrome TLS signatures to avoid basic bot detection) to scrape specific Google News sections: "Moore" (past 24h), "Trending", "National", and "Maryland".
   - Extracts raw article URLs by decoding the base64-encoded `jslog` parameters embedded in Google News links.

2. **Relevance Screening**:
   - Sends the list of extracted headlines to Claude Haiku to quickly score the relevance (0.0 to 1.0) of each article to Governor Moore.
   - Articles falling below a certain threshold are filtered out to save processing time and API costs.

3. **Tiered Article Fetching**:
   To robustly extract full article body text, the script uses a 3-tier fallback strategy:
   - **Tier 1 (HTTP)**: Standard HTTP GET requests using Chrome impersonation (`curl_cffi`). If the returned HTML is mostly a JavaScript shell, it moves to Tier 2.
   - **Tier 2 (Playwright)**: Launches a headless Chromium browser instance to fully render the DOM and extract the visible text.
   - **Tier 3 (Cloudflare)**: If Playwright fails, it utilizes Cloudflare's Browser Rendering `/content` API to fetch the page.

4. **Deep Analysis & Summarization**:
   - The full body text of relevant articles is passed to Claude Haiku.
   - The LLM extracts:
     - A sentiment score (-1.0 to +1.0)
     - The article Byline (Author/Date)
     - 4-8 bullet points of **Key Takeaways**
     - Exact **Direct Quotes** from or about the Governor.
   - The LLM also generates a 2-3 sentence overall summary of the day's coverage.

5. **Report Generation**:
   - The script categorizes the articles into Priority Mentions, Other Mentions, Trending, National, and Local.
   - It outputs the final digest to the console.
   - It saves a Markdown version to `daily_report_gnews.md`.
   - It saves a fully styled Microsoft Word document to `daily_report_gnews.docx` utilizing python-docx.
