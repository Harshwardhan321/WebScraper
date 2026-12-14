# WebScraper

WebScraper is a focused web-content extraction MVP. It accepts a public HTTP(S) URL, fetches the page with Python `requests` by default, optionally renders JavaScript with Playwright, and returns structured JSON for use in the React dashboard.

The project is intentionally small: there is no database, authentication system, scraping history, job queue, or persistence layer.

## Features

- Static HTML scraping with `requests` and BeautifulSoup.
- Optional JavaScript rendering with Playwright and Chromium.
- Extraction of titles, meta descriptions, headings, paragraphs, links, images, blockquotes, lists, tables, and common article metadata.
- CSV and Excel-compatible `.xls` exports generated from the current result in the browser.
- Loading, success, and error states in the dashboard.
- URL validation, redirect validation, response timeouts, response-size limits, and browser request filtering.
- Local-fixture pytest coverage for the backend.

## Technology stack

- Frontend: React, TypeScript, Vite, Tailwind CSS, Lucide React.
- Backend: Python 3.9+, FastAPI, Uvicorn.
- Extraction: Requests, BeautifulSoup4.
- Optional rendering: Playwright with Chromium.
- Testing: pytest with local HTML fixtures and mocked network/browser behavior.

## Architecture and workflow

1. The React dashboard sends `POST /api/scrape` with a URL and an optional `render_javascript` flag.
2. FastAPI validates the URL before dispatching the scrape.
3. Static mode uses `requests` with a 10-second timeout, manual redirect handling, and a 5 MB response limit.
4. Rendering mode creates a fresh, non-persistent Playwright browser context, allows JavaScript to run, and waits for network idle for up to 15 seconds.
5. Both modes pass the resulting HTML through the same BeautifulSoup extraction function.
6. The response is returned as structured JSON and displayed in separate dashboard cards.
7. CSV and Excel-compatible exports are generated client-side from the displayed result; exporting does not make another scrape request.

## Project structure

```text
WebScrapper/
├── backend/
│   ├── app/
│   │   ├── api/routes.py          # FastAPI endpoints
│   │   ├── models/scrape.py       # Request/response models
│   │   ├── services/scraper.py    # Validation, fetching, rendering, extraction
│   │   └── main.py                # FastAPI application and CORS
│   ├── tests/
│   │   ├── fixtures/              # Local HTML test documents
│   │   └── test_scraper.py        # Backend tests
│   ├── requirements.txt           # Runtime dependencies
│   └── requirements-dev.txt       # Runtime dependencies plus pytest
├── frontend/
│   ├── src/App.tsx                # Dashboard and client-side exports
│   ├── src/index.css              # Tailwind/global styles
│   ├── package.json
│   └── vite.config.ts
├── .gitignore
└── README.md
```

## macOS installation

Install Node.js and Python with Homebrew if they are not already available:

```bash
brew install node python
```

Create the backend environment and install dependencies:

```bash
cd ~/Developer/WebScrapper/backend
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m playwright install chromium
```

Install frontend dependencies in a second terminal:

```bash
cd ~/Developer/WebScrapper/frontend
npm install
```

## One-click macOS launcher

After the backend virtual environment and frontend dependencies are installed, double-click `start_webscraper.command` in the project root. It starts services on localhost, opens the dashboard at `http://127.0.0.1:5173`, and leaves the launcher terminal open for status messages.

If port 8000 or 5173 is already in use, the launcher leaves the existing process untouched and continues. Press `Ctrl+C` in the launcher terminal to stop only the servers started by that launcher. The backend is bound to `127.0.0.1` and is not exposed to the public network.

## Run the application

Start the backend:

```bash
cd ~/Developer/WebScrapper/backend
source .venv/bin/activate
python -m uvicorn app.main:app --reload --port 8000
```

The API is available at `http://localhost:8000`.

Start the frontend in a second terminal:

```bash
cd ~/Developer/WebScrapper/frontend
npm run dev
```

Open the Vite URL shown in the terminal, normally `http://localhost:5173`.

The frontend uses `http://localhost:8000` by default. Override it when needed:

```bash
VITE_API_BASE_URL=http://localhost:8000 npm run dev
```

## API

### `GET /health`

Returns service status:

```json
{
  "status": "ok",
  "service": "webscraper-api"
}
```

### `POST /api/scrape`

Request:

```json
{
  "url": "https://example.com",
  "render_javascript": false
}
```

`render_javascript` is optional and defaults to `false`.

Successful response shape:

```json
{
  "status": "success",
  "url": "https://example.com/",
  "title": "Example Domain",
  "meta_description": "",
  "headings": [
    { "level": 1, "text": "Example heading" }
  ],
  "paragraphs": ["Page paragraph text."],
  "links": [
    { "text": "Example link", "url": "https://example.com/next" }
  ],
  "images": [
    { "url": "https://example.com/image.png", "alt": "Example image" }
  ],
  "blockquotes": [
    { "text": "A quotation.", "cite": "https://example.com/source" }
  ],
  "lists": [
    { "ordered": false, "items": ["First", "Second"] }
  ],
  "tables": [
    { "headers": ["Name", "Value"], "rows": [["A", "1"]] }
  ],
  "article_metadata": {
    "author": "Author name",
    "publication_date": "2026-12-15"
  },
  "message": "Website scraped successfully."
}
```

Errors use FastAPI JSON error responses, for example:

```json
{
  "detail": "The request timed out while fetching the website."
}
```

Common status codes include `422` for invalid or unsafe URLs, `413` for responses over 5 MB, `502` for fetch/render failures, and `504` for timeouts.

## Extraction categories

- Title: the document `<title>` text.
- Meta description: the `description` meta tag content.
- Headings: all non-empty `h1` through `h6` elements with their level.
- Paragraphs: non-empty `<p>` elements.
- Links: anchor text and resolved absolute URL.
- Images: resolved image URL and `alt` text.
- Blockquotes: top-level blockquote text and optional resolved `cite` URL.
- Lists: top-level ordered/unordered lists and their direct item text. Nested lists are not emitted as duplicate top-level lists.
- Tables: top-level tables with header cells and data rows.
- Article metadata: common author and publication-date meta tags, with a `<time datetime>` fallback for dates.

Missing fields are represented by empty arrays or empty metadata strings.

## Exports

The dashboard provides category checkboxes and two export buttons:

- Export CSV creates a UTF-8 CSV with category, level, text, URL, alt text, and details columns.
- Export Excel creates an Excel-compatible `.xls` HTML table.

Exports use the current response in React state and do not make another HTTP request. If no category is selected, the dashboard displays an explanatory message.

## Testing

Install development dependencies:

```bash
cd ~/Developer/WebScrapper/backend
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
```

Run the backend suite:

```bash
python -m pytest tests -q
```

The automated tests use local HTML fixtures and mocked HTTP/Playwright behavior. They do not depend on public websites or external services.

Build the frontend:

```bash
cd ~/Developer/WebScrapper/frontend
npm run build
```

## Security and known limitations

- Only HTTP and HTTPS URLs are accepted.
- Credentials in URLs are rejected.
- Localhost, loopback, private, link-local, multicast, reserved, unspecified, and metadata-network IP destinations are rejected.
- Static redirects are manually followed and revalidated.
- Playwright browser requests are restricted to HTTP(S) and validated, including browser subrequests.
- Requests use a 10-second timeout and a 5 MB response limit.
- Playwright uses a fresh, non-persistent browser context and a 15-second page timeout.

Application-level DNS resolution still has a time-of-check/time-of-use gap: a hostname can theoretically resolve to a public address during validation and a private address when the client connects. This project does not claim to eliminate that DNS rebinding risk. Production deployments must add a network-level boundary, such as an SSRF-aware egress proxy or firewall/network namespace that denies loopback, private, link-local, multicast, reserved, and cloud-metadata destinations for both the Python process and Chromium.

Do not commit `.env` files, credentials, API keys, virtual environments, `node_modules`, build output, caches, or generated local directories. The repository `.gitignore` excludes these paths.

## Troubleshooting

### The frontend cannot reach the API

Confirm the backend is running on port 8000 and that the frontend uses the correct `VITE_API_BASE_URL`.

### Playwright reports a missing browser executable

Install Chromium from the activated backend environment:

```bash
python -m playwright install chromium
```

### A scrape times out

Try static mode first. JavaScript mode waits for network idle and is limited to 15 seconds; sites with long-lived connections may not complete within that limit.

### A URL is rejected

Only public HTTP(S) destinations are supported. Local, private, link-local, metadata, credential-bearing, and unresolvable destinations are intentionally rejected.

### Tests cannot resolve public domains

The automated suite should not require network access. Run it from the backend environment and confirm the local fixtures are present under `backend/tests/fixtures`.

## Contributing

1. Create a focused branch for your change.
2. Preserve the existing frontend/backend boundary and API compatibility.
3. Add or update local-fixture tests for backend behavior.
4. Run `python -m pytest tests -q` and `npm run build` before opening a pull request.
5. Document security implications and user-visible behavior in the pull request.

Keep pull requests narrowly scoped. New scraping capabilities should include extraction tests and should not introduce persistence, authentication, or unrelated product features without a separate design decision.

## License

No license has been selected for this project yet. All rights are reserved by default until a license is added.
