# YallaMotor KSA Used Cars Scraper (Python + nodriver)

Scrapes:

- Search page sections (by Arabic `aria-label`)
- Each card's detail page in a **new tab**
- Breadcrumbs (flattened)
- Title (H1)
- All image URLs (carousel + thumbnails)
- Saves results to MongoDB (upsert by `adId`)

## 1) Setup

```bash
python -m venv .venv
# Windows:
.venv\Scripts\activate
# macOS/Linux:
source .venv/bin/activate

pip install -r requirements.txt
```

Copy `.env.example` to `.env` and fill your values.

## 2) Run

```bash
python -m src.main
```

## Notes

- The site is React/Next.js; the scraper uses DOM evaluation rather than brittle classnames.
- If the website changes, update selectors in:
  - `src/scraper/search.py`
  - `src/scraper/detail.py`
