# Whitney Museum of American Art

## 1. Museum name and base URL

- **Name:** Whitney Museum of American Art (New York)
- **Main site:** https://whitney.org
- **API base:** https://whitney.org/api
- **Image CDN:** https://whitneymedia.org (S3 + CloudFront)
- **Open-access metadata repo (CSV, no images):** https://github.com/whitneymuseum/open-access
- **API docs:** https://whitney.org/about/website/api

The Whitney runs a documented, official REST API (JSON, roughly following
the JSON:API spec) at `whitney.org/api/*`, separate from its CC0 CSV
open-access dataset. Both were verified live for this doc — no scraping of
client-rendered JS bundles or `__NEXT_DATA__` was needed.

## 2. API endpoint for listing artworks

- **URL:** `GET https://whitney.org/api/artworks`
- **Method:** GET, no request body
- **Params:**
  - `page` — 1-based page number
  - `per_page` — page size; default **30**, verified working up to **500**
    with no visible cap (`?page=1&per_page=500` returned 500 records)
- Single artwork: `GET https://whitney.org/api/artworks/{tms_id}`
- Related endpoints (from docs, not needed for a harvest): `/api/artists`,
  `/api/artists/:id`, `/api/artists/:id/artworks`, `/api/exhibitions`,
  `/api/events`, `/api/guides`, `/api/pages`.

Verified live:

```bash
curl "https://whitney.org/api/artworks?page=1&per_page=500"
```

Returns HTTP 200, `{"data": [...], "meta": {"total": 27427}, "links": {...}}`.

**There is no rights/public-domain query filter parameter** — unlike LACMA's
`publicDomain: true` (docs/lacma.md §5), the endpoint has no facet or filter
for image rights at all. Every artwork with a cataloged image is returned
by an unfiltered crawl; rights must be assessed per record after the fact
(see §5).

## 3. Pagination strategy

- Page-based: `page` + `per_page` query params.
- Response envelope: `{"data": [...], "meta": {"total": N}, "links": {"prev", "next", "first", "last"}}`.
- Verified `meta.total: 27427` and, at the default `per_page=30`,
  `links.last: "https://whitney.org/api/artworks?page=915"` (27427/30 ≈ 915).
- No 10,000-row cap like LACMA was observed — `meta.total` reflects the true
  count and paging is not clamped. At `per_page=500` a full harvest is
  ~55 requests total.
- Stop condition: page until the returned `data` array is shorter than
  `per_page` (or past `links.last`).

## 4. Artwork metadata fields

Each `data[]` entry: `{"id": "<tms_id>", "type": "artwork", "attributes": {...}, "relationships": {"artists": {"data": [{"id", "type": "artist"}]}}}`.

Verified `attributes` keys (from live sampling):

| Field | Type | Notes |
|---|---|---|
| `id` / `tms_id` | int | Same value duplicated; canonical collections-management-system ID, used in `/collection/works/{id}` and API single-item lookups |
| `topgoose_id` | int | Internal CMS id for whitney.org itself; not useful externally |
| `title` | string | |
| `display_artist_text` | string | Free-text artist name(s), e.g. `"Jim Dine"` |
| `display_date` | string | e.g. `"1959–1960"`, `"c. 1965"` |
| `accession_number` | string | e.g. `"74.112"` |
| `dimensions` | string | Free text, e.g. `"Overall: 39 5/8 × 59 3/4 in. (100.7 × 151.8 cm)"` — physical object size, not image pixel size |
| `medium` | string | |
| `classification` | string | e.g. `"Paintings"`, `"Photographs"`, `"Prints"` |
| `department` | string | Only `"collection"` observed in sampling |
| `credit_line` | string | Acquisition credit, e.g. `"Gift of Andy Warhol"` |
| `description` | string (HTML) | Full caption paragraph; contains a `©` copyright notice inline when the work is under copyright (see §5) |
| `edition` | string \| null | |
| `publication_info` | string | |
| `object_label` / `alt_text` / `visual_description` | string \| null | Often null |
| `ai_alt_text` | string | Machine-generated alt text |
| `on_view` | bool | |
| `popularity` | float 0–1 | 30-day view-based score |
| `is_virtual`, `is_portfolio`, `portfolio`, `portfolio_id`, `portfolio_tms_id` | | Portfolio/series grouping |
| `created_at`, `updated_at` | timestamp | |
| `images[]` | array | `[{"id": <int>, "url": "https://whitneymedia.org/assets/artwork/{tms_id}/{filename}_cropped.jpg"}]` — 0, 1, or multiple entries (verified artwork 386 has 2 images, e.g. front/back or alternate views) |

Artist name/id comes from `relationships.artists.data[].id`, resolved via
`/api/artists/{id}` for full artist metadata (nationality, birth/death
dates, etc.) — not required for the fields requested here.

The CC0 `artworks.csv` (open-access repo) has a **different, narrower**
column set: `id,title,display_date,classification,medium,accession_number,
dimensions,publication_info,edition,credit_line,credit_line_repro,artists,
artist_ids`. Notably it has **no `images` field at all** — see §5/§6.

## 5. Rights filter — no verifiable per-record field, and no query filter either

This is the important caveat for Whitney, and it is **worse** than LACMA's
situation (docs/lacma.md §5), not equivalent to it:

- **The live `/api/artworks` endpoint has no rights/license/public-domain
  field on the artwork object**, and **no query-side filter parameter**
  either (no `publicDomain`, `rights`, `license`, or similar param exists —
  confirmed by testing and by the docs' "Fields" description, which lists
  only descriptive/editorial fields). So unlike LACMA, there is no
  server-side switch to trust at all.
- The only rights signal on an artwork is **unstructured**: the `description`
  HTML field contains an inline `©` copyright credit when the work is
  still under copyright, e.g. `"...© Jim Dine/Artists Rights Society (ARS),
  New York"`, and is silent (no `©`) when the museum has not printed a
  rights holder. The CC0 CSV's parallel field, `credit_line_repro`, is
  blank for **10,716 of 27,016** rows (~40%) and populated with a `©...`
  string for the rest — same signal, different container.
- **This is a heuristic, not a verified rights flag.** A blank/no-`©`
  record is *not* an authoritative CC0 or public-domain declaration by the
  Whitney — it just means the museum hasn't printed a named rights holder
  in that caption, which correlates with (but does not prove) the work
  being out of copyright (typically pre-~1930 works or works whose rights
  the museum itself holds outright). Detecting the substring `©` in HTML
  text is fragile (encoding variants, missing data, museum's own
  copyright vs. artist's).
- **The Whitney's own Terms explicitly reject a CC0/open reuse grant for
  images and API data.** The API docs page states: *"The data accessed
  through this API may be protected by copyright, and other restrictions,
  of the Whitney Museum of American Art and third parties. You may use
  this data for noncommercial educational and personal use and for 'fair
  use'..."* — i.e. the API (including `images[].url`) is licensed for
  noncommercial/fair-use only, not CC0, regardless of per-record copyright
  status.
- **The CC0-licensed open-access dataset (GitHub repo) explicitly excludes
  images**: *"Images are not included and are not part of the dataset."*
  Only text metadata (title, dates, credit lines, etc.) is CC0; there is no
  CC0 grant for any Whitney artwork image, public-domain-subject or not.
- Image permissions/licensing for any work (including ones with no printed
  copyright holder) are handled case-by-case through **Scala Archives**
  (firenze@scalarchives.com) per https://whitney.org/collection/images-and-permissions
  — the Whitney does not self-certify any image as unencumbered for reuse.

**Conclusion: Whitney has no verifiable, trustworthy CC0/public-domain
signal for images at all** — neither a per-record field nor a query filter.
A downloader can use "no `©` in `description`" as a best-effort proxy to
exclude clearly-copyrighted 20th/21st-century works, but should not
represent surviving records as confirmed public domain/CC0 the way an
explicit field (e.g. Belvedere's IIIF rights URI) or even a trusted
server-side filter (LACMA's `publicDomain` param) would allow. This museum
is a weaker open-access candidate than LACMA/Harvard/Belvedere on rights
rigor specifically, and that should factor into BUILD/TRIAGE prioritization.

## 6. Image URL format and size/rendition options

`images[].url` format: `https://whitneymedia.org/assets/artwork/{tms_id}/{filename}_cropped.jpg`

Verified live against artwork 2462 (`Jim Dine, The Black Rainbow`,
file `74_112_cropped.jpg`), by downloading and reading with PIL:

| Rendition | URL pattern | Dimensions | File size | HTTP status |
|---|---|---|---|---|
| Base (only rendition linked by the API) | `.../artwork/{id}/{filename}_cropped.jpg` | **1600 × 1058 px** | 583,768 bytes (~570 KB) | 200 |
| `small_` prefix | `.../artwork/{id}/small_{filename}_cropped.jpg` | 512 × 339 px | 88,258 bytes (~86 KB) | 200 |
| `medium_` / `large_` / `thumb_` / `thumbnail_` prefixes | tested, all | — | — | **403** (do not exist for this asset path) |

Only **two** renditions exist for artwork images (no archival/master TIFF
is publicly exposed at all, unlike LACMA's ~244 MB `print` TIFF). No query
parameters trigger dynamic resizing — tested and 403'd.

**Recommendation:** use the base rendition returned directly by the API
(`images[].url`, no prefix) — **1600×1058 px, ~570 KB, JPEG**. It is the
only rendition suitable for on-screen full-display use; the `small_`
variant (512×339) is thumbnail-grade and would look soft at wallpaper
scale. There is no oversized archival master to avoid — the base rendition
*is* the largest one Whitney serves publicly.

No hotlink protection / Referer requirement was observed — both renditions
returned HTTP 200 with a plain unauthenticated `curl` request with no
custom headers, served from S3 via CloudFront (`server: AmazonS3`,
`x-cache: Miss from cloudfront`).

## 7. Authentication requirements

**None. No API key, token, or registration of any kind is required.**

- `/api/artworks` and all `whitneymedia.org` image URLs respond to plain
  unauthenticated `curl` requests.
- The API docs page confirms this implicitly — it describes no auth step,
  only a request to "be respectful in your use of the API," and gives an
  email contact (`openaccess@whitney.org`) for questions/feedback, not for
  key issuance.
- This is a fully open, self-service, keyless public API — the easiest
  auth case possible (no signup form, no email approval wait, no
  developer-portal account).

## 8. Approximate collection size

- **27,427 artworks** total, per live `meta.total` on `/api/artworks`
  (unfiltered — this is the full catalogued collection, not a
  public-domain-only subset, since no such filter exists — see §5).
- The open-access CSV (`artworks.csv`) contains 27,016 rows (close to but
  not identical to the live API total — the CSV is a nightly-refreshed
  snapshot per the repo's own description, so the two numbers drift
  slightly over time).
- Whitney's own marketing copy states "27,000+ works by more than 4,000
  American artists" (whitney.org and the open-access repo description),
  consistent with the measured figures.
- Not every one of the 27,427 records necessarily has an image — the
  `images[]` array can be empty for some records (not separately counted
  in this pass; a harvester should skip artworks with `images: []`).

## 9. Rate limiting / terms of service constraints

- **No rate-limit headers observed** on `/api/artworks` responses (no
  `X-RateLimit-*`, `Retry-After`, etc. — checked via `curl -I`).
- The docs page's only guidance is qualitative: *"Please be respectful in
  your use of the API so that it may remain a performant resource for
  anyone who wishes to use it."* No documented numeric limit — self-throttle
  conservatively and back off on non-200 responses, same posture as LACMA
  (docs/lacma.md §9).
- **Terms of use (API):** data "may be protected by copyright... of the
  Whitney Museum... and third parties," usable for "noncommercial
  educational and personal use and for 'fair use'" only, with required
  retention of copyright/proprietary notices and attribution. This is
  **more restrictive** than a public-domain/CC0 grant — see §5.
- **Terms of use (CSV open-access dataset):** CC0 1.0 Universal, but
  **metadata only — no images** ("Images are not included and are not part
  of the dataset").
- Image reproduction/licensing requests are routed through Scala Archives
  (see §5), i.e. the Whitney treats image reuse as a permissions process,
  not a blanket open grant, regardless of what this doc's §5 heuristic
  says about individual records.

## 10. Pixel-dimension sourcing strategy

- **(a) Not available.** Neither `/api/artworks` list/detail responses nor
  any IIIF manifest include `width`/`height` fields — this is not a
  IIIF-based site at all (no `info.json`, no IIIF Presentation/Image API
  detected anywhere on whitney.org or whitneymedia.org).
- **(b) Not available.** No lightweight sidecar/info endpoint exists for
  `whitneymedia.org` assets; requesting `HEAD` only returns
  `content-length` (file bytes), not pixel dimensions.
- **(c) Applies.** Use `src/utils.py`'s `fetch_remote_image_dimensions()`
  against the **base rendition URL directly**
  (`https://whitneymedia.org/assets/artwork/{tms_id}/{filename}_cropped.jpg`,
  the same URL recommended in §6) with a partial streamed read — no
  archival master exists to avoid (unlike LACMA's 244 MB TIFF; Whitney's
  largest rendition is only ~570 KB), so there is no separate "smallest
  suitable rendition" to substitute: the recommended display rendition
  *is* already small enough that even a modest partial-header read (a few
  KB, well under the ~570 KB full file) is the cheapest correct approach.
  Do **not** read dimensions off the `small_` (512×339) variant as a proxy
  for the base rendition's size — the two are independently generated
  crops/resizes and their pixel ratios were observed to differ slightly
  (1600:1058 = 1.5123 vs. 512:339 = 1.5103), so only a direct read of the
  rendition actually being linked/downloaded is accurate.

## Summary for downloader implementation

1. `GET https://whitney.org/api/artworks?page={n}&per_page=500`, no auth,
   no headers required; loop until `data` shorter than `per_page` or past
   `meta.total` (27,427 records, ~55 requests at `per_page=500`).
2. Skip records where `images` is empty; otherwise take
   `images[0].url` as the image URL (verified 1600×1058, ~570 KB JPEG,
   no query-param resize, no Referer/hotlink gate).
3. Fields: `id`/`tms_id` (id), `title`, `display_artist_text` (artist),
   `display_date`, `medium`, `classification`, `credit_line`,
   `accession_number`.
4. Rights: **no trustworthy field or filter exists** (§5). Best-effort
   proxy only — flag/exclude records whose `description` contains `©`;
   treat survivors as "no rights holder printed," not as confirmed
   CC0/public domain. Document this limitation to any downstream consumer;
   do not silently label these CC0.
5. Pixel dimensions: call `fetch_remote_image_dimensions()` on the same
   `images[0].url` used for download (partial header read) — no cheaper
   source exists (§10).
6. No API key needed at all (§7) — this museum is not blocked on
   credential acquisition, only on the rights-rigor caveat in §5.
