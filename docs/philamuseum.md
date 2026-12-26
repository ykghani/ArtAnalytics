# Philadelphia Museum of Art (PMA)

All facts below were verified with live requests on 2026-11-07. PMA publishes **no
documented public API and no open-access/CC0 program** (no developer portal, no
open-access page: `https://www.philamuseum.org/open-access` returns 404). The
data source is the museum's own Next.js collection site, reverse-engineered.

## 1. Museum name and base URL

- **Name:** Philadelphia Museum of Art
- **Site / collection browser:** https://www.philamuseum.org/collection
- **Object detail page:** `https://www.philamuseum.org/objects/{objectID}`
  (`/collection/object/{id}` 308-redirects to it)
- **Search backend:** Algolia, app `X6LQJKEE40`, index `collection`
- **Image server:** https://iiif.micr.io (Micrio, IIIF Image API 3.0, level 2)

## 2. Listing endpoint

PMA has no "list public-domain works" endpoint. Listing and rights come from two
different sources, and the join key is `objectID`.

**Metadata/listing (Algolia, unofficial):**

```
POST https://X6LQJKEE40-dsn.algolia.net/1/indexes/collection/query
X-Algolia-Application-Id: X6LQJKEE40
X-Algolia-API-Key: f42fa6c68b53c57e31423969d0dc6cbf     (search-only key from the site's public JS bundle)
Content-Type: application/json
{"params":"query=&hitsPerPage=1000&page=0&filters=dateBegin>=1850 AND dateBegin<1851"}
```

(The multi-query form `POST /1/indexes/*/queries` with `{"requests":[{"indexName":"collection","params":"..."}]}`
is what the site uses; both work. No Referer/Origin header was required for `/1/indexes/collection/query`.)
Single record: `GET .../1/indexes/collection/{objectID}` (verified for `1`).
Index stats: 170,147 entries, last updated 2026-08-05. Other sort replicas exist
(`collection_title_asc`, `collection_artist_asc`, `collection_dated_asc`, ...).

**Rights/ID enumeration (no API):** object pages are server-rendered; the
sitemap `https://www.philamuseum.org/sitemap.xml` links `sitemap-collections/1`
through `/5` (40,000 URLs each, last has 10,170), 170,170 `/objects/{id}` URLs
in total (ids range 0–999999, sparse).

**Algolia has no rights field** (and no `hasImage` flag), so Algolia alone cannot
produce a public-domain list. The rights check requires fetching each object page (§5).

## 3. Pagination strategy

- Algolia `page`/`hitsPerPage` (page-based, 0-indexed; `hitsPerPage` up to 1000 accepted).
- **Hard 1000-hit window per query**: `page=10, hitsPerPage=100` returns the error
  "you can only fetch the 1000 hits for this query ... use the browse method". The
  search-only key cannot call browse.
- To crawl all 170k records, slice by filters so each slice is <1000 hits, e.g.
  `dateBegin` one-year ranges (`dateBegin>=1850 AND dateBegin<1851` → 1,065 hits, so
  some years still need a second filter like `classification:...`), or skip Algolia
  paging entirely: take IDs from the sitemap and call `GET /1/indexes/collection/{objectID}`.
- Filterable facets seen: `department`, `classification`, `artist`, `place`,
  `style`, `dated`, `packageId`, `onView`; numeric: `dateBegin`, `dateEnd`.
- Department counts: Prints, Drawings, and Photographs 121,928; European Decorative
  Arts and Sculpture 11,574; American Art 11,489; Costume and Textiles 11,227;
  East Asian Art 5,794; European Painting 3,491; South Asian Art 3,408; Contemporary
  Art 887; Archives 176; Rodin Museum 144; Dietrich American Foundation 24; Special Exhibitions 5.

## 4. Artwork metadata fields

Algolia hit (verified keys): `objectID` (string, == `/objects/{id}`), `objectNumber`
(accession), `title`, `artist` (display name, e.g. "Artist/maker unknown"), `dated`,
`dateBegin`, `dateEnd`, `medium`, `classification`, `department`, `place[]`, `style[]`,
`onView`, `packageId[]`, `href` (`/objects/{id}`), and `media`:

```json
"media": {"_type":"micrio","shortId":"kMXOM","url":"https://iiif.micr.io/kMXOM/full/512,/0/default.jpg","width":128,"height":108}
```

`media.width/height` are **not** the image's real pixel size (always ~128px on the long
edge; a 5662x4692 image reports 128x106). Records without `media` can exist (1 of 560 sampled object pages had no image).

Object page record (embedded in the Next.js RSC flight data, `self.__next_f.push`
chunks of the raw HTML — **not** `__NEXT_DATA__`; it is an App Router site): `ObjectID`,
`ObjectNumber`, `Department`, `Classification`, `Dated`, `DateBegin/End`, `Medium`,
`Dimensions`, `CreditLine`, `Titles[].Title`, `Constituents[]` (`DisplayName`, `DisplayDate`,
`Role`, `Nationality`), `Geography[]`, `OnView`, and `Views`:

```json
"Views": {"ObjectID":1, "PrimaryView":{"MainFile":"1985-52-14886-pdp.jpg",
  "micrio":{"shortId":"kMXOM","isFinished":true,"customId":"...","hasError":false,"id":"..."}},
  "RightsType":"Public Domain", "RightsTypeID":4, "DownloadBehavior":140, "AccessionNumber":"1985-52-14886"}
```

## 5. Rights filter

**Per-record, verifiable field — but only on the object page, and it is NOT CC0.**

- Field: `Views.RightsType` (string) with numeric `Views.RightsTypeID`, in the object page
  RSC payload. Not in the Algolia index.
- Enum values observed in 560 random object pages (ID → label): `4` **Public Domain**
  (380, ~68%), `6` No Known Claimant (58), `8` AAMD (44), `12` Licensed with Restrictions
  (39), `1` ARS (20), `9` No Infringement (8), `11` License Acquired (9),
  `10` PMA Owns Copyright (1). Others may exist.
- `DownloadBehavior` is correlated: 140 for PD / No Known Claimant / No Infringement /
  License Acquired, 3 for AAMD and ARS, 139 for Licensed with Restrictions. Its meaning
  is undocumented, so don't use it as the rights signal.
- **Recommended filter: `RightsType == "Public Domain"` (`RightsTypeID == 4`) only.**
  Exclude "No Known Claimant", "No Infringement", "AAMD", "License Acquired" — they are
  explicitly "no known restrictions"-style claims, not clearance.
- **Caveat, stated plainly:** PMA does not issue a CC0 grant. The site's per-object
  disclaimer reads "Images on this site are shared for educational use. For image rights,
  permissions ... email library@philamuseum.org", and the Terms (https://www.philamuseum.org/legal)
  say the images "are generally of artworks in the public domain" and the museum
  "makes no representation or warranty" about rights information. So `RightsType: Public Domain`
  is the museum's per-record PD assertion — the strongest signal available — not a license.
  Unlike LACMA's server-side `publicDomain` param, it can be checked per record, but that
  costs one object-page fetch (~160 KB HTML) per work, since the search index lacks it.

## 6. Image URL format and renditions

Image server: IIIF Image API 3.0 at Micrio. `shortId` comes from Algolia `media.shortId`
or the object page `PrimaryView.micrio.shortId`. Only the primary view appears in
Algolia; additional views were not investigated. Template:
`https://iiif.micr.io/{shortId}/{region}/{size}/{rotation}/default.jpg`
(also `.png`/`.webp`; qualities default/gray/color; CORS open; `cache-control: max-age=31536000`).
There is no fixed named-rendition set; arbitrary sizes are allowed (`sizeByW`, `sizeByH`,
`sizeByWh`, `sizeByConfinedWh`, `sizeByPct`). Plain `W,` **errors (400) if W exceeds the
native width** unless prefixed `^`. Measured sizes:

| Request | Result |
|---|---|
| `full/512,/0/default.jpg` (Algolia `media.url`) | thumbnail, ~50 KB (kMXOM) |
| `full/1200,/0/default.jpg` (site's og:image) | 1200px wide, 180–330 KB |
| `full/2000,/0/default.jpg` | 2000px wide, 470–915 KB; 400 if native <2000 wide |
| `full/max/0/default.jpg` | native size: 1500x1259 → 448 KB; 4592x5470 → 2.3 MB; 5662x4692 → 5.4 MB; 6648x6204 → 6.0 MB |
| `full/!2560,2560/0/default.jpg` | fit within 2560x2560, never upscales: 5662x4692 → 2560x2121, 1.1 MB; 1500x1259 → native 448 KB |

Native sizes across 9 sampled paintings ranged 1500px to 6648px on the long edge. There
is no multi-hundred-MB master; the largest `max` JPEG seen was ~6 MB. `maxArea` in info.json is 17,550,000 px.

**Recommendation for wallpaper:** `https://iiif.micr.io/{shortId}/full/!2560,2560/0/default.jpg`
— a ≤2560px long-edge JPEG (~0.4–1.1 MB), full-screen quality and safe for small images.
Not the 512 thumbnail, and no need for `max`. (Do not use `^` forms, which upscale.)

## 7. Authentication

**No auth required, and no registration step.** Concretely: (1) the Algolia
search-only key above is shipped in the museum's public front-end JS and worked from curl
with no signup; (2) object pages and `iiif.micr.io` need no key. It is not a
documented API key, so PMA could rotate it without notice. If it breaks, re-extract it
from the `/collection` page's JS chunks (search for `X6LQJKEE40`). `research_summary.json`
therefore has `auth_required: false`.

## 8. Collection size

- Algolia index `collection`: **170,147** records (sitemap: 170,170 object URLs).
- Public Domain share: 380 of 560 randomly sampled object pages (**~68%, ±4%**) →
  roughly **115,000 public-domain works**. This is a sampling estimate, not an exact count, because
  rights can't be queried in aggregate. Each sampled page had a primary image except 1.
- Dominated by prints and photographs (Prints 84,239; Photographs 32,946 in the index
  of which Carl Van Vechten alone is 10,948).

## 9. Rate limits / terms

- No rate-limit headers from Algolia, `www.philamuseum.org` (Cloudflare), or iiif.micr.io.
  No limit documented; self-throttle (a few req/s) and back off on 429/5xx.
- Terms of use: https://www.philamuseum.org/legal — assume rights are held unless
  content is identified as public domain; no CC0/open-license grant; the museum disclaims
  accuracy of rights info. Programmatic use of Algolia/object pages isn't addressed.
- Object page footer: "Images on this site are shared for educational use."

## 10. Pixel-dimension sourcing

**(b) applies** — a lightweight IIIF sidecar:

`GET https://iiif.micr.io/{shortId}/info.json` → `"width"` and `"height"` (real native
pixels, tiny JSON; verified e.g. kMXOM = 1500x1259, 97626's image = 5662x4692, and `full/max` matches).

- (a) does **not** apply: Algolia `media.width/height` are ~128px placeholders, and the
  object page `micrio` block has no dimensions.
- (c) is unnecessary, though `fetch_remote_image_dimensions()` on the 512px rendition would only give thumbnail size, which is wrong.
- Note: the shortId must be known; Algolia provides it for free. If rights filtering already
  fetched the object page, `PrimaryView.micrio.shortId` is there too.

## Summary for downloader implementation

1. Enumerate IDs from `sitemap-collections/1..5` (or slice Algolia by `dateBegin` etc.).
2. For each id, fetch `/objects/{id}`, parse RSC chunks, keep `Views.RightsType == "Public Domain"`.
3. Metadata from Algolia `GET /1/indexes/collection/{id}` (`title`, `artist`, `media.shortId`).
4. Dimensions from `iiif.micr.io/{shortId}/info.json`; image URL `.../full/!2560,2560/0/default.jpg`.
5. Treat as unofficial; assert PD per museum record, not CC0.
