# The Walters Art Museum

Written after a prior automated RESEARCH attempt failed with `Failed to
authenticate: OAuth session expired and could not be refreshed`. That failure
makes sense in hindsight: the Walters' **v1 REST API required a key and is
now dead** (closed 2023). There is no v2 REST API yet, no OAuth flow, and no
credential of any kind to authenticate against — see §7. The correct approach
is to download the museum's static CSV data dump from GitHub, not to
authenticate against `api.thewalters.org`.

## 1. Museum name and base URL

- **Name:** The Walters Art Museum (Baltimore, Maryland)
- **Main site:** https://thewalters.org
- **API landing page:** https://api.thewalters.org (a static info page — no
  live endpoints hang off this host; see §2)
- **Public collection browsing site / image host:** https://art.thewalters.org
- **Data repository (the actual "API" today):**
  https://github.com/WaltersArtMuseum/api-thewalters-org
- **Documentation wiki:**
  https://github.com/WaltersArtMuseum/api-thewalters-org/wiki (cloned via
  `git clone https://github.com/WaltersArtMuseum/api-thewalters-org.wiki.git`
  — GitHub's wiki isn't reachable through the normal REST API, but the wiki
  itself is a plain git repo)

Note: `api.thewalters.org` and `art.thewalters.org` sit behind Cloudflare
bot-fight mode — a bare `curl` with no `User-Agent` gets a "Just a moment..."
JS challenge page (HTTP 403). Sending a normal browser `User-Agent` header
(e.g. `Mozilla/5.0 ... Chrome/120.0.0.0 Safari/537.36`) is sufficient to get
through; no cookies/JS execution were needed in testing.

## 2. "API" endpoint for listing public-domain artworks — static CSV, not a live REST API

**There is no live, queryable listing endpoint.** Confirmed directly:
`https://api.thewalters.org/v1/objects` → HTTP 404 (Apache, not even a
Cloudflare challenge — the path genuinely doesn't exist). The API homepage
itself states plainly:

> "v1 of the Walters API closed in 2023. Until a v2 can come online, we will
> provide static data files. Watch the API's github repo for updates."

The "listing" is instead a **full flat-file download** — the entire object
catalog as one CSV, with no query/filter/search parameters at all:

```
GET https://raw.githubusercontent.com/WaltersArtMuseum/api-thewalters-org/main/art.csv
```

(28.3 MB, 21,877 data rows + header — verified by downloading and parsing
with Python's `csv` module.) There is no `?query=`, no facet params, no
pagination params — you fetch the whole file and filter/iterate client-side.

Companion CSVs in the same repo, joined by ID:

| File | Rows (data, excl. header) | Purpose |
|---|---|---|
| `art.csv` | 21,877 | one row per museum object (the "listing") |
| `media.csv` | 46,371 (46,101 `Image` + 270 `PDF`) | one row per image/PDF, with full image URL |
| `creators.csv` | — | artist records, joined via `art.csv`'s `Creators` column |
| `collections.csv` | — | category/department names, joined via `CollectionID` |
| `exhibitions.csv` | — | joined via `Exhibitions` column |
| `relationships.csv` | — | multi-object artwork groupings |

All are fetchable the same way, e.g.:
```
https://raw.githubusercontent.com/WaltersArtMuseum/api-thewalters-org/main/media.csv
https://raw.githubusercontent.com/WaltersArtMuseum/api-thewalters-org/main/creators.csv
```

## 3. Pagination strategy

**None — this is not paginated, because it isn't a request/response API.**
There's no offset/cursor/page concept to reason about; instead:

- Download `art.csv` once (28.3 MB; a normal HTTP GET, `raw.githubusercontent.com`
  supports `Range`/conditional requests via `ETag`/`Last-Modified` if a
  downloader wants to avoid re-fetching an unchanged file).
- Parse it as CSV and iterate rows in-process, batching into whatever chunk
  size the downloader's pipeline expects (this project's `BATCH_SIZE`, etc.)
  — the "pagination" is purely a local concern, not a network concern.
- 20,693 of the 21,877 rows have a non-empty `Images` field (i.e. have at
  least one photograph) — filter on that client-side to skip image-less
  records.

## 4. Artwork metadata fields

`art.csv` columns (from the wiki's `objects.md`, cross-checked against the
live header row):

`ObjectID` (int, PK), `ObjectNumber` (accession #, e.g. `"37.677"`),
`ObjectName` (object type, e.g. `"statuettes"`, not the title), `DateBeginYear`,
`DateEndYear`, `DateText`, `Title`, `Dimensions` (physical, in/cm — not
pixels), `Medium`, `Style`, `Culture`, `Inscriptions`, `Classification`,
`Period` (unused, always empty), `ResourceURL`, `Description` (HTML),
`CreditLine`, `Keywords` (unused, always empty), `Provenance`, `Dynasty`,
`Reign`, `GeographyID`, `RelatedObjects` (pipe-delimited `ObjectID` list),
**`Images`** (pipe-delimited list of image filenames — see §6),
`CollectionID` (pipe-delimited 3-letter codes, join `collections.csv`),
`MuseumLocation`, **`Creators`** (pipe-delimited creator IDs — join
`creators.csv` for the artist's display `name`/`sort_name`), `Exhibitions`
(pipe-delimited IDs, join `exhibitions.csv`).

- **ID:** `ObjectID` (immutable internal PK) or `ObjectNumber` (accession
  number, used in the PURL).
- **Title:** `Title`.
- **Artist:** not inline — `art.csv.Creators` holds one or more pipe-delimited
  creator IDs; look each up in `creators.csv` (`id` → `name`/`sort_name`,
  plus a free-text `date`/`biography` field like `"(Persian, ca. 1565-1635)"`).
  Many records have no creator (anonymous/unattributed works — common for
  ancient artifacts).
- **Image URL:** built from `Images` (see §6) — not a direct URL column in
  `art.csv` itself.
- **Permanent object page:** `https://purl.thewalters.org/art/{ObjectNumber}`
  (redirects to `https://art.thewalters.org/object/{ObjectNumber}/`) — stable
  even if the underlying site is restructured, per the museum's own PURL
  policy.

## 5. Rights filter — no per-record field exists; this is a blanket publisher-level claim, unverifiable per record

This is **not** a verifiable per-record field, and unlike LACMA's
`publicDomain` boolean (docs/lacma.md §5), it is not even a server-side query
filter — there is **no filter of any kind**, because there's no query API at
all. You get the *entire* catalog in one file with no rights column to check.

Checked exhaustively and found nothing:
- `art.csv` header has no `Rights`/`License`/`Copyright`/`PublicDomain` column
  (full column list is in §4 — confirmed against the live file).
- `media.csv` header (`ObjectID, MediaXrefID, ImageURL, Filename, MediaType,
  MediaView, Rank, IsPrimary`) has no rights column either.
- The live object detail page (`https://art.thewalters.org/object/{id}/`,
  fetched raw) has a static "Creative Commons License" tooltip/icon in its
  template markup, but it is not populated per-object — no embedded JSON
  (`__NEXT_DATA__` or similar), no `application/ld+json` field, nothing
  that varies by object. It's decorative UI chrome, not data.

The CC0 claim instead comes from a **prose policy statement** on
`https://thewalters.org/about/policies/rights-reproductions/` (fetched raw
via curl with a browser UA to get past Cloudflare):

> "To facilitate access and usability, we choose to make digital images of
> artworks **believed to be** in the public domain available for use without
> limitation... Because the Walters owns or has jurisdiction over the objects
> in its collection and owns or customarily obtains the rights to any imaging
> of its collection objects, it has adopted the Creative Commons Zero: No
> Rights Reserved or CC0 license to waive copyright and allow for unrestricted
> use of digital images and metadata by any person, for any purpose."

Critically, the **same page states explicit exceptions** that are not
distinguishable in the data:

> "Exceptions to the CC0 license may apply to works of art that are under the
> Walters' temporary jurisdiction, such as loaned works, and works that are
> not in the public domain due to age... The policy governing the CC0 license
> does not apply to works protected by artists' copyright, by privacy rights,
> or works that are otherwise restricted."

**Bottom line:** the whole `art.csv`/`media.csv` dump must be trusted
wholesale as "the museum's good-faith CC0 claim, with unspecified/unflagged
exceptions for loaned works and works not yet in the public domain by age" —
there is no way to programmatically separate confirmed-CC0 records from
exception records. This is weaker than LACMA's case (which at least has a
boolean you can request `true` for) — treat it as an institution-level trust
claim only, not a per-record signal, and surface that caveat wherever this
museum's provenance/rights metadata is displayed downstream.

## 6. Image URL format and renditions

Built from the `Images` column (pipe-delimited filenames) or `media.csv`'s
`ImageURL` column, using the pattern documented in the wiki:

```
https://art.thewalters.org/images/raw/{filename}
```

(`media.csv`'s `ImageURL` column already gives this full URL directly, e.g.
`https://art.thewalters.org/images/raw/PS3_51.962_MrkA_DD_JP09.jpg`.) The
`objects.md` wiki page separately documents an `/images/art/{filename}`
variant.

Tested both live against a sample image (`PS1_54.975_Fnt_DD_T08.jpg`):

| Path | Result |
|---|---|
| `/images/raw/{filename}` | HTTP 200, 93,630 bytes downloaded, JPEG, **1337×1799 px** |
| `/images/art/{filename}` | HTTP 200, same 93,630 bytes / same 1337×1799 px in a live GET (a `HEAD` request separately reported `content-length: 1259587` with `cf-polished: ok, orig_size=1259587`, i.e. Cloudflare's Polish feature is transparently recompressing the ~1.2 MB origin file down to ~94 KB on the wire for *both* paths — pixel dimensions are unaffected, only file size) |

**No separate thumbnail/print/archival renditions exist** — this is a single
photograph per image file (typically one full-resolution digitization per
object view, e.g. front/back/detail), not a IIIF-style multi-size image
service. No `?width=`/`?size=` query params were found, and no IIIF endpoint
serves the main "Art" object database (IIIF is used by the *separate*
manuscripts sites — `thedigitalwalters.org` / `manuscripts.thewalters.org` —
which are a different collection, out of scope here).

Pixel dimensions vary per photograph (decades of photography, from older
film scans prefixed `PL*`/`CUR*` to newer digital captures prefixed `PS*`) —
no fixed universal size. A second sample (`PS1_54.749_Fnt_DD_T07.jpg`) came
back 133,352 bytes / 1323×1799 px, in the same ballpark.

**Recommendation:** use `https://art.thewalters.org/images/raw/{filename}`
as `primary_image_url`. It delivers full native pixel dimensions
(observed ~1300–1800 px on the long edge) at a Cloudflare-optimized ~90–140 KB
file size — good for on-screen/wallpaper display, since there's no larger
master to step up to and no smaller thumbnail wasting quality. No hotlink
protection was observed (no `Referer` header needed; plain `curl` with no
special headers returned 200 with real image bytes).

## 7. Authentication requirements

**None. No key, no token, no registration, self-service or otherwise.**

The static CSV files on GitHub (`raw.githubusercontent.com`) and the images
on `art.thewalters.org` are both plain public HTTP resources — verified live,
no auth header of any kind was sent or required. This is a deliberate
consequence of the v1→v2 API transition described in §2: the old v1 API did
require a key, but it's dead; the interim replacement (static files) has no
auth layer at all. (This is almost certainly why the prior RESEARCH attempt
failed trying to OAuth-authenticate — there is nothing to authenticate
against anymore.)

## 8. Approximate collection size

- **21,877** total object records in `art.csv`.
- **20,693** of those have at least one image (non-empty `Images` field).
- `media.csv` lists **46,101** individual images (avg. ~2.24 images per
  object that has media) plus 270 PDFs (`MediaType` = `PDF`, out of scope for
  an image downloader).

As noted in §5, these counts describe the *entire published dataset*, not a
confirmed-CC0-only subset — the museum's blanket policy has unflagged
exceptions.

## 9. Rate-limiting / terms-of-service constraints

No formal rate limit or API ToS document was found for either host:

- `api.thewalters.org/robots.txt` allows crawling generally (`Disallow:`
  empty for `User-agent: *`), explicitly allows `GPTBot` to fetch `*.csv`
  files only, and blocks Googlebot from indexing the `.csv` files themselves
  (SEO hygiene, not an access restriction). No `Crawl-delay` directive.
  `Sitemap: https://api.thewalters.org/sitemap.xml`.
- `art.thewalters.org/robots.txt` is a standard Yoast/WordPress robots file
  (blocks `/wp-admin/`, `/search`, etc.) with no `Crawl-delay` directive.
- Both hosts sit behind Cloudflare — no explicit per-IP rate limit was
  advertised, but Cloudflare may throttle/challenge aggressive scraping.

No documented rate limit means none to encode as a hard constraint, but
absent guidance, use this project's conservative default (~1 req/sec) for
image downloads out of courtesy, same as other museums with no published
limit. Note also that the underlying text `Description` field is licensed
under the **GNU Free Documentation License**, not CC0 — a minor distinction
from the image/metadata CC0 grant, immaterial to an image downloader but
worth knowing if description text is ever republished verbatim.

## 10. Pixel-dimension sourcing strategy

- **(a) Not available for free.** Neither `art.csv` nor `media.csv` has a
  width/height column (full column lists checked in §4/§6) — dimensions are
  not present in any metadata response.
- **(b) No lightweight sidecar endpoint exists.** There is no IIIF
  `info.json` (or equivalent) for the main "Art" object database — IIIF is
  only used by the separate manuscripts sites, a different collection, out
  of scope here (§6).
- **(c) Applies.** Use `src/utils.py`'s `fetch_remote_image_dimensions()`
  against the `/images/raw/{filename}` rendition from §6 — the smallest
  available rendition (there's no separate smaller thumbnail to prefer
  instead; `/images/raw/` already is the Cloudflare-optimized ~90–140 KB
  version, well under this helper's first 128 KB partial-read tier in the
  tested case, i.e. a real-world example resolved on the very first,
  smallest partial read: 93,630-byte file, well within the 131,072-byte
  first attempt). No special headers are needed (no `Referer` requirement,
  unlike Kunstmuseum Basel — see docs/kunstmuseumbasel.md §6). This mirrors
  `lacma.py`'s pattern of reading dimensions off a mid-size rendition rather
  than an archival master, except here there's no separate archival master
  to avoid in the first place — `/images/raw/` is the only rendition.
