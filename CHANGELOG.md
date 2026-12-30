# CHANGELOG

All notable changes to this project will be documented in this file.

## Unreleased

### Added
- `downloads`: Downloaded audio files now carry the database's
  canonical metadata tags (title, artist, album, track/disc numbers,
  genre, year, plus the track's cover art when the file has none):
  local uploads with stale tags, external-library copies and tagless
  external-provider downloads are all stamped during ZIP
  materialization without modifying the original files. The new
  `downloads.write_tags` setting (default: true) opts out for
  byte-identical archives.
  ([`e0fb6df`](https://git.platypush.tech/blacklight/songhive/commit/e0fb6df4a53f25633b9ff98cb7125a0504f6718c)).

## 0.4.31

### Fixed
- `api`: Artist, playlist and track responses no longer spend minutes
  of pure CPU re-parsing the configuration: the response builders used
  a second, uncached copy of the provider stream policy lookup, so the
  memoization from the previous fix never covered the per-track hot
  path; they now delegate to the memoized streaming service lookup.
  ([`21bb9e9`](https://git.platypush.tech/blacklight/songhive/commit/21bb9e957a2e43f325f8ee40ff8d60ab1883d089)).

## 0.4.30

### Fixed
- `streaming`: Large cloud-backed artist and playlist responses no
  longer spend minutes of pure CPU re-parsing the configuration: the
  provider stream policy is now resolved once per provider type
  instead of re-reading the whole config for every track, which made
  a single `GET /api/v1/artists/<id>?include=albums,tracks` request
  time out.
  ([`b9533b4`](https://git.platypush.tech/blacklight/songhive/commit/b9533b436dab658def89b62694daa0d4e43529a6)).

## 0.4.29

### Added
- `uploads`: Audio uploads no longer always run MusicBrainz
  enrichment: the Files upload form gains a default-checked "Fetch
  metadata (MusicBrainz)" option and the file upload APIs accept an
  `enrich` query parameter, so recordings, podcasts and speech can be
  uploaded without unrelated release metadata being applied.
  ([`26fe7fe`](https://git.platypush.tech/blacklight/songhive/commit/26fe7feed842f3560e3935a1218ff27ac31550e8)).

### Fixed
- `storage`: Audio rehashing no longer counts every file as failed
  with newer ffmpeg, which emits the streamhash output as
  `<stream>, <size>, <hash>` instead of `hash=<value>` — the CSV form
  is now parsed alongside the legacy one, ignoring comment and
  metadata lines.
  ([`da06fb2`](https://git.platypush.tech/blacklight/songhive/commit/da06fb20b40028046ac94ea286a71ad1ea618b3e)).

- `player`: Playback from the Android PWA no longer stops 1-2s into a
  new track when the screen is locked, and Bluetooth play/pause
  controls keep working: track changes hand playback to the preloaded
  element instead of reassigning the stream URL, which used to orphan
  the media session and let Android freeze the hidden page.
  ([`29a831a`](https://git.platypush.tech/blacklight/songhive/commit/29a831a79a5221f1942414f9a8a094eff7407481)).

## 0.4.28

### Added

- `external`: Tracks shared through external libraries are no longer
  duplicated per account: when two users' libraries list the same
  provider entity (Tidal/YouTube/Jellyfin) or hold identical audio
  content, sync attaches both to one shared Track row, so plays,
  favorites and edits land on the same record for every connected
  account. Deleting a library or a user account keeps shared tracks
  alive for the remaining accounts, and an album row that went away
  with its original owner is re-linked on the next sync.
  ([`a5d6d2b`](https://git.platypush.tech/blacklight/songhive/commit/a5d6d2b9dc3fef71ebd47011e1f3afb782d92e73)).
- `search`: Provider search now covers locally shared external
  libraries: a user can search the Tidal/YouTube/Jellyfin catalog of a
  `local`/`public` external library shared on the instance (results
  are labelled "shared by {owner}" and read-only — importing into
  another user's library stays owner-only).
  ([`7522d90`](https://git.platypush.tech/blacklight/songhive/commit/7522d90fa0bd5b41195d170fbd2fe7efd18e7060)).

### Fixed

- `ws`: Repeated failed WebSocket authentications no longer crash the
  handler with an OverflowError once a stale client accumulates ~1074
  consecutive attempts — the reconnect backoff exponent is capped, so
  the 4001 close frame is always delivered.
  ([`f923848`](https://git.platypush.tech/blacklight/songhive/commit/f923848d0af671a73ba385e583b9ee6af0293eba)).
- `external`: External library visibility is now honored end to end: the
  Tidal/YouTube device-auth connect flow no longer auto-saves the form
  (a "local" visibility choice could be silently lost), and the
  `/libraries` index no longer hides non-private user-scoped external
  libraries — a `local`/`public` one is listed like any other library
  of the same visibility, making family-instance sharing discoverable.
  ([`3c81b8f`](https://git.platypush.tech/blacklight/songhive/commit/3c81b8f46b3006d613ab3684fc6c7f0782356b87)).

## 0.4.27

### Fixed

- `streams`: Playback now skips tracks that resolve to no playable
  source instead of stalling — the queue advances past them (bounded)
  and skipped tracks no longer record listens.
  ([`571756a`](https://git.platypush.tech/blacklight/songhive/commit/571756ae30a338c167210600a8e6278d33c4fced)).
- `api`: File and track downloads now finish database work before
  streaming bytes, preventing bursts of media fetches (e.g. Fediverse
  crawlers) from exhausting the connection pool and making the instance
  unavailable.
  ([`c744fd6`](https://git.platypush.tech/blacklight/songhive/commit/c744fd64eec72150981ca769591c58b023d31ed5)).

## 0.4.26

### Fixed

- `metadata`: Untagged audio files in external libraries no longer
  import under "Unknown Artist" with their full path as the title —
  artist, album, title and track/disc numbers are now derived from the
  file's `Artist/Album/NN - Title.ext` path when embedded tags are
  missing or hold placeholders, and MusicBrainz enrichment queries with
  those hints instead of the raw path. Track edits also keep a new
  `artist_name` when `extra_artists` is sent in the same request.
  ([`1f2031c`](https://git.platypush.tech/blacklight/songhive/commit/1f2031c16d2e24a3999e9a1d8760510d1bd0173b)).

## 0.4.25

### Fixed

- `federation`: Shared-inbox `QuoteRequest` deliveries are now processed
  under the quoted object's owning actor instead of the instance actor,
  so the issued `QuoteAuthorization` is attributed to the post's author
  as FEP-044f requires — quotes of user posts no longer stay pending on
  Mastodon.

## 0.4.24

### Added

- `meta`: Emit `rel="me"` link tags for each user link in profile
  page head tags so external services can verify the profile owner's
  identities.
  ([`1cabb44`](https://git.platypush.tech/blacklight/songhive/commit/1cabb44b55eeabe5b187704c39d206d2dfc1ff30)).

## 0.4.23

### Added

- `federation`: Served object documents now advertise `replies`,
  `likes`, `shares` and `quotes` collection references, each backed by a
  new paged `OrderedCollection` endpoint
  (`GET /users/{username}/objects/{object_id}/{collection}`). Items merge
  local `Activity` rows with confirmed remote interactions from pubby's
  storage (deduplicated, public-addressing only) so remote servers can
  discover the interactions an object received — previously they were
  only visible through the local API.

## 0.4.22

### Fixed

- `federation`: Render actor bios through pubby's hashtag-aware
  `render_bio_html` — bio `#hashtags` become absolute `rel="tag"` links
  and are advertised as `Hashtag` entries in the actor's `tag` array so
  remote servers can index them.
  ([`3e1c409`](https://git.platypush.tech/blacklight/songhive/commit/3e1c4090adba9961cf9293d3a5d8a5c10a92b383)).

## 0.4.21

### Fixed

- `frontend`: Boot the SPA without Web Storage — under Firefox ETP /
  Tor Browser third-party storage blocking (e.g. `/embed/{type}/{id}`
  iframes), every `localStorage`/`sessionStorage`/`document.cookie`
  access threw a `SecurityError` that killed startup at module import.
  All storage access now goes through no-throw helpers
  (`frontend/src/utils/storage.ts`) so embeds and the app itself render
  anonymously when persistence is unavailable.

## 0.4.20

### Fixed

- `subsonic`: Accept bare `/rest/<method>` endpoints (no `.view`
  suffix) and always emit fields strict decoders require — music
  folder ids are stable ints, album/song/playlist payloads always
  carry `created`/`changed`/`duration`, directory children emit
  `mediaType` and an `entry` mirror, and `getPlayQueue`/`getLyrics`/
  `getArtistInfo`/`getScanStatus` return complete objects — fixing
  login and browsing crashes in clients like Resonance and Navic.
  ([`806e485`](https://git.platypush.tech/blacklight/songhive/commit/806e48586fa6d29f41bf87a926bca2647fa36835)).

## 0.4.19

### Added

- `subsonic`: Add apiKey-only authentication and user endpoints.
  ([`68c0fcb`](https://git.platypush.tech/blacklight/songhive/commit/68c0fcb2378f72dd7b9126c17d566d02f0066651).
- Add a per-page selector for track lists — the page size control
  supports custom values and propagates through list composables and
  remote entity paging.
  ([`1fa7364`](https://git.platypush.tech/blacklight/songhive/commit/1fa7364b798d72b33255240d57ee8bca8aac7984)).

### Fixed

- `share`: Public share pages for external-library tracks now render an
  inline audio player — streamable external refs are resolved per
  requester policy and capabilities and played through the stream
  endpoint, while policy-denied viewers still see metadata only.
  ([`8b35724`](https://git.platypush.tech/blacklight/songhive/commit/8b3572498f944da3a86737a83d57edda85857fbe)).
- `external`: Prefer local file sources over cloud providers — a track's
  external refs are evaluated in preference order (file-backed first,
  entity providers last) so an inactive, disabled or policy-denied ref
  no longer masks a servable one, and `dedup_musicbrainz` now matches
  tracks by `musicbrainz_id`, attaching provider items to locally backed
  rows without clobbering their metadata.
  ([`6e2d9c3`](https://git.platypush.tech/blacklight/songhive/commit/6e2d9c3b74a39fca0faece66b46ad9b20cd7d454).
- `scrobbler`: Allow MD5 signature hashing in FIPS mode.
  ([`b1e4d0b`](https://git.platypush.tech/blacklight/songhive/commit/b1e4d0b444038758719b6c0efc0d36fbbc6242834e)).
- `api`: Disable sha1 security enforcement for ETag hashing.
  ([`c854f3c`](https://git.platypush.tech/blacklight/songhive/commit/c854f3cd353cd884e7f567e4d0bf0ada1d071958)).
- `frontend`: Fixed a missing type on actionHandlers.
  ([`12b84a8`](https://git.platypush.tech/blacklight/songhive/commit/12b84a8dfbfb3df5a3bdf305eeb6f1acf74f2dc8).

## 0.4.18

### Added

- `federation`: Remote Funkwhale album pages now list their tracks —
  Funkwhale `Album` documents carry no children collection, so when a
  lookup addressed a `/library/albums/<id>` page URL the matching REST
  listing is fetched, each track's federation `id` is dereferenced
  through the normal ActivityPub path, and `audio_url` is seeded from
  `listen_url` so the tracks are playable immediately.
  ([`72e2168`](https://git.platypush.tech/blacklight/songhive/commit/72e2168184347e18e820b150593ea9602071411e)).

### Fixed

- `federation`: Remote container pages populate children and metadata
  for dialects like Bandwagon's — multi-valued `type` arrays
  (`["Album", "Article"]`) no longer 500 lookups, linked children
  collections (`tracks`/`items`/`orderedItems`/`collection`, including
  bare `OrderedCollection` documents) are scanned and cached, items
  parent to their `album`/`track.album` when no `library` link
  exists, catalog entities no longer report their HTML page URL as
  playable audio, and sparse track payloads fall back to the cached
  parent album/actor for `artist_name`/`album_name`. Album pages
  also no longer lose their track list on the first visit — the
  activity-materialization response now carries the full object — and
  childless cached containers lazily rescan their linked collection
  on lookup and view.
  ([`ce39288`](https://git.platypush.tech/blacklight/songhive/commit/ce39288d27eec008e115212a97ef35df3dee0ed3)).
- `scrobbler`: Listens of remote (federated) tracks now reach Last.fm —
  sparse remote payloads (e.g. Bandwagon `Audio` items with no
  `artist_credit` and `album` as a bare URL) were scrobbled with an
  empty `artist`, which the service rejects; submission fields now fall
  back to the cached parent album/actor metadata like the API
  responses do.
  ([`b12d0f4`](https://git.platypush.tech/blacklight/songhive/commit/b12d0f490e854ef595dd882b485455f7fa1988e3)).

## 0.4.17

### Fixed

- `federation`: Remote `Audio` documents that embed a `track` stub
  sharing the parent's id (e.g. Bandwagon) no longer clobber their own
  cache row — embedded music docs now only seed missing rows, so
  fetched `Audio` records keep their `audio_url`, payload and public
  visibility and remote Bandwagon tracks are playable again.
  ([`278db11`](https://git.platypush.tech/blacklight/songhive/commit/278db117a54ebc543e0243f3f03481426be6e958)).

## 0.4.16

### Fixed

- `federation`: Actor profile links now emit bare URLs in
  `PropertyValue` attachments instead of `rel="me"` HTML anchors —
  Funkwhale <= 2.0.x declares `attachment[].value` as a URL field, so
  the anchor form made actor documents fail validation whenever a
  remote Funkwhale dereferenced a track, album or library attributed
  to a Songhive user (fetches errored with `attachment: Enter a valid
  URL`). Verified-link (`rel="me"`) badges are unaffected — Mastodon
  linkifies bare URLs in profile fields.
  ([`f369a14`](https://git.platypush.tech/blacklight/songhive/commit/f369a14d21da91d16b492c433477eea554df00cf)).

## 0.4.15

### Added

- `federation`: FEP-be68 audio object interoperability — `Audio`
  objects now emit ISO 8601 `xsd:duration` durations and
  `artist_credit` alongside the legacy `artists` (with both shapes
  understood inbound), restoring import into Funkwhale >= 2.x; actors
  serve a real paginated outbox (public `create`/`announce` envelopes)
  and `following` collection, activity envelopes dereference at
  `/users/{u}/activities/{id}`, catalog `Track`s and `ArtistCredit`s
  get their own URLs under `/music/tracks/{id}`, and a new
  `artist_credits` model backs multi-artist tracks end to end —
  editable via the `artist_credits` API field, populated on import
  from multi-valued `artist` tags, external-library sync and
  MusicBrainz enrichment, and rendered with joinphrases on the track
  page.
  ([`5eb8b02`](https://git.platypush.tech/blacklight/songhive/commit/5eb8b02b740a813d0d5040d1575ef743fb1b61da)).

## 0.4.14

### Fixed

- `playerbar`: The player bar no longer disappears completely when the
  queue is empty — as long as at least one enabled remote output
  exists, it stays up with just the output selector, so playback can
  be moved to an output whose session queue is not empty.
  ([`bcd89c9`](https://git.platypush.tech/blacklight/songhive/commit/bcd89c98d9a7b35d253e448e10bb3fdc651b89aa)).

## 0.4.13

### Fixed

- `player`: Switching the output back to "This device" restores the
  device's own queue and playback status — the player bar previously
  kept showing the remote session's track and play state while the
  local engine kept running underneath; it is now paused for the
  duration of the remote session and its stale events can no longer
  overwrite the reported status or the persisted local queue.
  ([`46a3c4f`](https://git.platypush.tech/blacklight/songhive/commit/46a3c4f1dff7b898f0b288be87a94d2c8d09e9cd)).

## 0.4.12

### Added

- `frontend`: Artists, albums and playlists browse lists now offer an
  A–Z index — a letter strip jumps straight to the first items under
  each initial, backed by new `/initials` endpoints with offsets and
  on-demand page loading around the jump target.
  ([`4b6edea`](https://git.platypush.tech/blacklight/songhive/commit/4b6edeacb7afa4bc1d00006eaa0bfa70b20307f6)).

## 0.4.11

### Changed

- `homepage`: The desktop screenshot in the project homepage's hero
  section is now hidden on mobile viewports, where it previously
  rendered squashed below the fold.
  ([`d0c72bb`](https://git.platypush.tech/blacklight/songhive/commit/d0c72bb6d6ad6aa4160e7388cdf2e47c451dc62c)).

### Fixed

- `streams`: Live mountpoint playback no longer fails on clients with
  the PWA service worker — the worker treated `/streams/…` mounts as
  cacheable assets, replaying a stale partial body to the `<audio>`
  element (playback stopped seconds after play) and holding each
  attempt's background fetch connected to the mount for the worker's
  lifetime, which inflated the listener count and could saturate the
  per-mount listener cap. Ranged and `audio`/`video` requests now
  always bypass the cache, `no-store` responses are never cached, and
  stale entries are purged on activation.
  ([`c485d04`](https://git.platypush.tech/blacklight/songhive/commit/c485d0479a560d0fa18f62cc1a437d081cdacb65)).

## 0.4.10

### Added

- `outputs`: Add a per-output listen-recording toggle — a new
  `record_listens` field on server outputs gates whether listens on that
  output are recorded in history, stats and scrobbles, exposed in the
  output settings UI and enforced by the stream worker.
  ([`534b5d2`](https://git.platypush.tech/blacklight/songhive/commit/534b5d294f3e87c540484e5008fbeeb4e6c7d54a)).
- Playlists and libraries can now be shared with collaborators —
  grantees with the collaborator role get write access, items record
  who added them, and a new "Received shares" tab lists everything
  shared with you along with a leave-share action.
  ([`fa8265d`](https://git.platypush.tech/blacklight/songhive/commit/fa8265dd4883c6d7dbf23cc29578c8bdc5c00699)).
- `streams`: Owners of native HTTP mounts can now broadcast live audio
  from their device — a Record button on the stream card captures
  microphone input in the browser (MediaRecorder over an authenticated
  WebSocket) and serves it to every listener on the mount through the
  existing stream pipeline, pausing the queue for the broadcast and
  resuming it afterwards.
  ([`8130440`](https://git.platypush.tech/blacklight/songhive/commit/81304406d78c89c92004ad69715408962c9ac052)).

## 0.4.9

### Added

- `ui`: External library badges and library views now show
  provider-specific icons — a new `ProviderIcon` component maps each
  provider to its brand or solid icon (with an inline SVG for
  Jellyfin) across track badges, playlist cards and detail views.
  ([`13625be`](https://git.platypush.tech/blacklight/songhive/commit/13625bec241e541f938c5c727ca901a0f4085491)).

### Fixed

- Device authorization verification URIs returned by external
  providers are now normalized — `https://` is prefixed when the URI
  is missing a scheme, fixing broken "verify device" links.
  ([`914beed`](https://git.platypush.tech/blacklight/songhive/commit/914beedc78f5a6e24ee5a19d96934bfb6f504ca6)).
- `external-libraries`: Editing an external library no longer drops
  stored config keys the provider template doesn't manage — saves,
  OAuth and device-auth flows now echo back unmanaged keys such as
  `access_token`, `user_id` and `auth_mode`, which the full-config
  PATCH replacement previously discarded, failing validation.
  ([`55ed786`](https://git.platypush.tech/blacklight/songhive/commit/55ed786ccbc55b6ca056ae665b003bb933403ae8)).

## 0.4.8

### Added

- `external`: TIDAL provider search now resolves direct `tidal.com` URLs —
  pasting a track, album, artist or playlist link (canonical `/browse/…`
  or share-link form, on `tidal.com` or its subdomains) looks the entity
  up by id instead of text-searching the catalog.
  ([`126ceb1`](https://git.platypush.tech/blacklight/songhive/commit/126ceb1d1376cf788be3f20138dc3b8f832fa6ca)).
- `homepage`: Add a standalone Songhive project homepage — a static
  landing page introducing the platform and its features.
  ([`fb3ff31`](https://git.platypush.tech/blacklight/songhive/commit/fb3ff31db55cb1a75e87f8e01fb2a3e45b6cbcdf)).
- `playlists`: Playlists synced from external providers now report
  their backing provider type in the API, and the web UI shows a
  provider badge on playlist cards and in the playlist detail header —
  same-named playlists from different providers are no longer
  indistinguishable.
  ([`557459a`](https://git.platypush.tech/blacklight/songhive/commit/557459a3cb17e9539878aa811013cf0e3fca3c4d)).

### Fixed

- `youtube`: Free-text search works again for OAuth-connected YouTube
  libraries — catalog queries no longer authenticate innertube calls
  with the OAuth Bearer token, which YouTube rejects with HTTP 400
  "Request contains an invalid argument" (direct URL lookups were
  unaffected); browser sessions keep authenticated search.
  ([`2c7b4dc`](https://git.platypush.tech/blacklight/songhive/commit/2c7b4dc6c621111147c890c78eb3b54f6024ce9b)).
- `external`: YouTube playlist imports no longer credit the playlist
  owner as the track artist — `playlistItems` payloads now map the
  uploader channel (`videoOwnerChannelTitle`), and re-syncs re-point
  `artist_id` on tracks materialized before the fix (immutable
  providers never rewrite payloads, so the stale artist survived every
  re-sync). Tracks with local metadata edits are left alone.
  ([`dbef6f7`](https://git.platypush.tech/blacklight/songhive/commit/dbef6f722620fb7626020c4b23d73edd4f4767a6)).

## 0.4.7

### Fixed

- `payments`: Stripe Connect account creation no longer fails on
  unapproved platforms — the controller combination shipped in 0.4.6
  (`express` dashboard with `losses_collector=stripe`) is gated behind
  Stripe's Express + Stripe-managed-liability preview, and
  `losses_collector=application` requires platform-managed-risk
  approval. The new `payments.stripe_dashboard` setting
  (`express`|`full`, default `full`) pins a responsibilities
  combination Stripe accepts for each dashboard: `full` uses
  `stripe`/`stripe` (the self-serve path), while `express` uses
  `application` fees plus the configurable losses collector for
  approved platforms.
  ([`9791c0f`](https://git.platypush.tech/blacklight/songhive/commit/9791c0ff2791fad2a94a4c27109a1ed7cde5582c)).

## 0.4.6

### Added

- `external`: Add a YouTube provider with video variant playback — an
  entity-backed adapter (ytmusicapi + Data API) authenticates per
  device, streams resolve via yt-dlp with audio-only and optional
  video variants, and `stream_variants` / `?variant=video` are exposed
  through the API and the SPA track view.
  ([`d58274a`](https://git.platypush.tech/blacklight/songhive/commit/d58274a7622282df2f298e2a7aba5cdcbfe0bf0f)).
- `payments`: Stripe Connect's `losses_collector` is now configurable
  through the new `payments.stripe_losses_collector` setting (default
  `stripe`), applied when creating v2 Connect accounts.
  ([`4a43a15`](https://git.platypush.tech/blacklight/songhive/commit/4a43a1573eb116c43798d7c06efa31517fdb1783)).

## 0.4.5

### Added

- `streams`: Stream owners and admins can now manage mounts directly
  from the stream directory — new endpoints toggle a stream's enabled
  state and send play/pause commands, directory responses expose
  `can_manage` and `playback_state`, and the stream card shows manage
  actions, a paused badge and busy handling.
  ([`a90d05c`](https://git.platypush.tech/blacklight/songhive/commit/a90d05ce2f322df26152069744513afc45aa9e4a)).

### Fixed

- `federation`: ActivityPub object permalinks (`/users/:u/objects/:id`)
  now resolve in the SPA — front proxies that serve the SPA shell for
  browser traffic bypassed the backend's redirect and landed visitors
  on a 404. The SPA gains a matching route that resolves the permalink
  through `/remote/lookup` (with an `/activities/lookup` fallback), and
  local targets are exempt from the `remote_search_access` policy so
  anonymous callers resolve too.
  ([`f48627e`](https://git.platypush.tech/blacklight/songhive/commit/f48627e9eeb0cc003e5668f8382693ae6e83c63b)).
- `streams`: Stream cards now stretch to the full viewport width on
  mobile instead of keeping their desktop fixed width.
  ([`0e3be66`](https://git.platypush.tech/blacklight/songhive/commit/0e3be66e34b1724fe3fd6589f6f40ab968a55842)).

## 0.4.4

### Added

- `streams`: Stream status and now-playing updates are now pushed to
  clients over WebSocket — public mounts broadcast on the streams
  topic and private mounts go to their owner only — and the streams
  page refreshes live, with a 30 s polling fallback.
  ([`6baf4dd`](https://git.platypush.tech/blacklight/songhive/commit/6baf4dd4717fb87c19c22300cdd186f924429eb9)).
- `streams`: User profile pages gained a Streams tab listing that
  user's visible mounts, backed by a new `owner_username` filter on
  the stream directory endpoint; the stream card is now a shared
  component reused by the directory and profile views.
  ([`1fdda97`](https://git.platypush.tech/blacklight/songhive/commit/1fdda9775d20ffaa5695d8c55e73dd4414787246)).
- `player`: The play queue can now be saved as a playlist — a modal
  prompts for a name and visibility and persists the queued items in
  order, the save action hides when there is nothing saveable, and
  the queue panel gained a maximize toggle.
  ([`a550cd0`](https://git.platypush.tech/blacklight/songhive/commit/a550cd0ca727fccd22a87ef711828b548abdf3f2)).

### Fixed

- `streams`: Fixed intermittent playback stops at track changes on
  local HTTP streams — failed source advances now retry idempotently
  (pausing into silence on exhaustion), mount liveness and listener
  presence are refreshed on timers so they no longer expire mid-flow,
  encoder restarts no longer splice a new container into open
  responses, and the web player auto-reconnects ended or errored live
  audio with bounded backoff.
  ([`207c871`](https://git.platypush.tech/blacklight/songhive/commit/207c87167dd9aadb8715ac9b363d977e195ed1d2)).
- `queue`: Queue edits no longer interrupt playback on remote or
  shared outputs — removing a track or choosing "play next" used to
  restart the output on a stale index and resume paused sessions, and
  clearing the queue no longer leaves the stored queue behind. Rapid
  back-to-back edits compose on the in-flight queue, duplicate track
  rows no longer mis-target removals, and Enter on a row's remove
  button no longer also triggers the row's play action.
  ([`ca370a7`](https://git.platypush.tech/blacklight/songhive/commit/ca370a785d4f9db58900be03f585efa24112c8ba)).

## 0.4.3

### Fixed

- `federation`: Hardened the ActivityPub dereference path against fetch
  stampedes — a boosted post previously made hundreds of remote instances
  re-render the same documents concurrently on fresh database connections,
  exhausting Postgres `max_connections`.
  - DB layer: `init_db` builds a bounded `AsyncAdaptedQueuePool` engine
    per event loop honoring `database.pool_size` / `max_overflow` and the
    new `pool_timeout` / `pool_recycle` / `pool_pre_ping` settings; pool
    saturation and Postgres-side `too_many_connections` now fail fast
    with `503` + `Retry-After` instead of hanging.
  - Document cache: dereference endpoints (actor documents, objects,
    quote authorizations, collections, nodeinfo, WebFinger, music
    entities) serve through a shared `pubby.cache.DocumentCache` — a
    bounded LRU+TTL store with single-flight coalescing
    (`federation.document_cache_ttl_seconds`, default 60 s; misses cached
    ≤ 15 s; stale-if-error). Tuple cache keys make invalidation
    element-wise so endpoints cannot poison each other's keys, and
    mutations drop entries on `after_commit` so concurrent renders cannot
    re-cache pre-commit rows (the listener ignores SAVEPOINT releases,
    which also fire `after_commit`). Approving a follow request drops the
    local followers-collection entry; admin suspension, payment
    deactivation and account deletion clear the whole cache, since
    non-user-keyed documents (`trackpage`/`act`/`lib`/`artist`/`album`)
    would otherwise keep serving a removed user's content until TTL.
    Track mutations invalidate on the mutation itself — a public →
    private PATCH drops the cached public document even with no live
    publication rows to retract, and payload re-syncs drop the
    object/activity documents they rebuild; album/library PATCH routes
    and the album/artist/library deletion paths drop their own documents
    the same way. Responses emit `Cache-Control` advertising the cache
    entry's *remaining* freshness (an exhausted-freshness response gets
    `max-age=0, must-revalidate`; a disabled cache gets `no-store`),
    `Vary: Accept` and `ETag` (conditional requests get 304).
  - Storage: all pubby access goes through the memoized
    `federation.storage.get_federation_storage` (pubby's
    `get_db_storage`) — each uncached call used to build a new engine and
    run `create_all`, leaking a connection pool per call. The shared
    sync pool is fixed at 2+3 connections, which also bounds each Celery
    prefork child. The shared document cache is also handed to
    `bind_activitypub`/`ActivityPubHandler`, so pubby's own adapter
    routes are cached and invalidate on their mutations; Songhive's
    WebFinger route keys stay in Songhive's own namespace instead of
    pubby's.
  - Edge: the reference nginx config caches anonymous AP-JSON fetches
    (`proxy_cache` + `proxy_cache_lock` single-flighting), bypasses the
    cache for HTML/credential-bearing requests, ignores upstream `Vary`
    so raw `Accept` strings cannot fragment the normalized key classes
    (`*/*` counts as HTML-capable, matching the app), and ships a per-IP
    GET `limit_req` (429) that requires `set_real_ip_from` for the front
    proxy before enabling. The app bounds every cacheable response with
    `X-Accel-Expires` = min(remaining freshness,
    new `federation.edge_cache_ttl_seconds`, default 15 s), so the edge
    TTL can never outlive the app's freshness policy and the staleness
    window after an app-side clear is hard-bounded; edge stale serving is
    disabled (outage resilience comes from the app's stale-if-error).
    The compose PostgreSQL service gets `max_connections=200` headroom.

## 0.4.2

### Added

- `streams`: A new `/streams` page (backed by `/api/v1/streams`)
  lists the instance's native HTTP mounts — tokenless streams are
  visible to everyone, token-protected and disabled ones only to
  their owner — with owner info, online status, now-playing
  metadata, a listener estimate, an embedded live player and
  player-bar handoff. Also fixes flaky embed playback: the worker
  now batches control-command bursts into a single decoder sync
  instead of restarting the source per command, and live embeds no
  longer react to the global player's shared `isPlaying` flag.
  ([`c3ada51`](https://git.platypush.tech/blacklight/songhive/commit/c3ada518812574818ee37ccc662ad3b53c2d8865)).

### Fixed

- `federation`: Inbound notes that mention or address a local user —
  or reply to or quote a locally owned activity — are now materialized
  even when the author is not followed, so they render as interactive
  cards instead of read-only snapshots, and non-public notes confined
  to local addressees mirror with `mentioned` visibility.
  ([`7d13b93`](https://git.platypush.tech/blacklight/songhive/commit/7d13b933ebe550c83404577e64fcba28e7777bbe)).
- `users`: Local followers and follow requests now display the bare
  username — the responses carry a `local_username` field used to
  override the handle and display fields.
  ([`8e18f13`](https://git.platypush.tech/blacklight/songhive/commit/8e18f13a8da9120273be626a1bc52d1cb625cf60)).

## 0.4.1

### Added

- `api`: Media download requests are now rate-limited via a new
  `auth.rate_limit_media_requests` setting (image downloads are
  exempt), and download responses are served with
  `Cache-Control: immutable` headers.
  ([`345fee4`](https://git.platypush.tech/blacklight/songhive/commit/345fee4157254095ad7b0b680f66c14e0ee116e3)).
- Collection-wide shuffle play: track lists gained a "Shuffle play"
  action that queues a randomized slice of the collection and refills
  the queue with more random tracks as it nears the end, including in
  shared playback sessions.
  ([`bff6b07`](https://git.platypush.tech/blacklight/songhive/commit/bff6b07d71a1d2c1148e688d8e3d1c76d90802b0)).

### Changed

- `streaming`: Tracks start playing much sooner — stream requests no
  longer pay the ORM relationship-loading cascade on the database
  before the first byte, TIDAL DASH segments are fetched concurrently
  before the ffmpeg remux, and remuxed MP4 files are written with
  faststart so browsers can demux them without a tail-range probe.
  Repeat-one is now visually distinct from repeat-all and manual
  next/previous still navigates the queue in repeat-one mode,
  shuffle-fetched tracks outside the rendered list show artist, album
  and cover, and external playlist/album contents no longer stall
  behind database lock waits during lazy refreshes.
  ([`3027a7a`](https://git.platypush.tech/blacklight/songhive/commit/3027a7a66893a3b1b115545b9b4e2d7983bdb4b7)).

## 0.4.0

### Added

- `payments`: Add Stripe-powered sales and memberships — tracks can
  be gated behind a purchase or a membership. Adds checkout, billing
  and redeem views, webhook-driven order/subscription fulfillment,
  purchase and membership notifications, and admin controls.
  ([`98b13fb`](https://git.platypush.tech/blacklight/songhive/commit/98b13fb86da945b5adc99d169002c54582ad16db)).
- `uploads`: Enforce per-user upload quotas on media uploads — a new
  `storage.upload_quota` default with per-user overrides caps file,
  library and image uploads (returning 403 on exceed). The effective
  quota and usage are exposed on `/users/me`, with an admin quota API
  and UI.
  ([`1b2fbd1`](https://git.platypush.tech/blacklight/songhive/commit/1b2fbd194640104d3ceb161fa9871b7906905d38)).

## 0.3.10

### Fixed

- `frontend`: The mobile navigation sidebar opens again — the RTL CSS
  transform had raised the off-canvas rule's specificity above the
  open-state selector, so the sidebar never slid back in.
  ([`3af52ba`](https://git.platypush.tech/blacklight/songhive/commit/3af52ba80b285a03cac5743c7dde1e595e3d0971)).

## 0.3.9

### Added

- Albums and playlists can now be exported as M3U playlists, with
  access tokens either embedded or non-public tracks excluded, via new
  `/m3u` endpoints and a download action in the UI.
  ([`534d1e1`](https://git.platypush.tech/blacklight/songhive/commit/534d1e18bff4d2a5ec83d493f5941c5f1be6423c)).
- `streams`: Now-playing metadata is pushed to audio outputs on track
  change — HTTP mounts interleave ICY `StreamTitle` blocks for clients
  sending `Icy-MetaData: 1`, and Icecast outputs publish the title via
  the admin metadata API (Snapcast is unsupported).
  ([`27407b3`](https://git.platypush.tech/blacklight/songhive/commit/27407b35deaa05d16bdd0b25c7ca1e725ed6db6e)).
- `i18n`: Add an Italian locale, and a "Browser default" language
  option in the profile Interface tab that picks the locale from the
  browser's preferred languages.
  ([`e83ac48`](https://git.platypush.tech/blacklight/songhive/commit/e83ac48b249fcf6c5bcd7c58a6781748a4a3a063)).
- `i18n`: Add an Arabic locale with right-to-left layout support.
  ([`b5744cf`](https://git.platypush.tech/blacklight/songhive/commit/b5744cf7eefab8cdb7794558ac68e7da4e16e747)).
- `i18n`: Add a Spanish locale.
  ([`427f701`](https://git.platypush.tech/blacklight/songhive/commit/427f7019cde30dc54dcff9dcf0f748f7d077acab)).
- `search`: Pasting a local, share or remote URL into search now
  resolves it directly to the matching result.
  ([`24a9b5b`](https://git.platypush.tech/blacklight/songhive/commit/24a9b5b9ad501b414336b17764654e49289ad235)).

### Fixed

- `external`: Containers removed by the provider (e.g. a delisted TIDAL
  album) are now marked as missing instead of triggering a refetch on
  every view.
  ([`e31ee30`](https://git.platypush.tech/blacklight/songhive/commit/e31ee30ed9755bbbfb232d1f2084914393cd12a1)).
- `redis`: Fix intermittent "Future attached to a different loop" 500
  errors on unrelated endpoints by keeping one shared async Redis
  client per event loop.
  ([`7c88e09`](https://git.platypush.tech/blacklight/songhive/commit/7c88e093eea590f813838acbc4c4cb920f7d6bda)).

## 0.3.8

### Changed

- `orm`: Large collection relationships (library/playlist/album/artist
  tracks, external-library items, tag/genre associations, podcast
  episodes) are no longer eagerly loaded, so plain entity queries stop
  materialising the whole reachable object graph — this fixes the
  external-library watchdog re-loading ~100k ORM objects every 5
  seconds and speeds up library and playlist API endpoints.
  ([`291ba5c`](https://git.platypush.tech/blacklight/songhive/commit/291ba5c590fa79fcc14f01ead1fec32daf5c42c0)).

### Fixed

- `frontend`: The `publish` flag is now sent on the request body only
  when the content is actually editable.
  ([`dad091b`](https://git.platypush.tech/blacklight/songhive/commit/dad091b5467651cd10e8fdc81443b9d73bbba6fd)).
- `tidal`: Albums and artists materialised as a side-effect of track
  imports now receive artwork — track-derived artists no longer stay
  imageless, album covers are filled on every track resolution, and
  artist images are backfilled once per sync pass (existing local
  artwork is never overwritten).
  ([`b93a893`](https://git.platypush.tech/blacklight/songhive/commit/b93a893a4982066e66cc7cecd03371518a6467fc)).

## 0.3.7

### Added

- `tidal`: First-class TIDAL external-library provider — connect an
  account via device authorization or PKCE, sync saved tracks, albums,
  artists and playlists, lazy-load playlist and album contents with
  configurable TTLs and a manual refresh, and stream or download via
  codec-aware remuxed DASH segments (FLAC or M4A). Track metadata is
  immutable and cached in a shared provider catalog; editing is
  limited to local genres and tags, and federation publishes
  metadata-only browse links rather than proxied audio.
  ([`c22cefe`](https://git.platypush.tech/blacklight/songhive/commit/c22cefef03199ffd21998b7dcfbe3133cbb23ab6)).
- Making a track public no longer auto-federates it — the track PATCH
  endpoint takes an explicit `publish` flag, and the track and bulk
  edit UIs show a "Publish on the Fediverse" checkbox before a
  `Create(Audio)` activity is sent to followers.
  ([`5e6e0ea`](https://git.platypush.tech/blacklight/songhive/commit/5e6e0ea503b50cfaf6e03bf61f3b188cb35e7aa2)).
- `artist-view`: Albums on artist pages are now sorted by release
  year (newest first) by default.
  ([`c935ec3`](https://git.platypush.tech/blacklight/songhive/commit/c935ec32bb65d24fb3109db94156f1f848235a7b)).

### Fixed

- `musicbrainz`: Cover-art enrichment no longer picks the first
  title-matching release, which often resolved to bootlegs, promos or
  limited editions — releases are now ranked by title match, status,
  disambiguation, release-group type, Cover Art Archive availability,
  release date and country, and the album is re-linked to the release
  that actually provided artwork.
  ([`bfbe8a4`](https://git.platypush.tech/blacklight/songhive/commit/bfbe8a4a6de0e0be3829fdf39bac77e5e604ca16)).

## 0.3.6

### Added

- `frontend`: Album, artist and track pages now show inline Play and
  Share actions, with the remaining entity actions collapsed into an
  overflow menu that gained play-all/enqueue, download, favorite,
  enrich and RSS/Atom feed items.
  ([`7b119dd`](https://git.platypush.tech/blacklight/songhive/commit/7b119dd3c650bea39363cc16d9b41db34fed18e1)).
- `celery`: Tasks now route across three queues — `celery`,
  `scrobbles` and `bulk` — so a fresh library sync no longer starves
  scrobbles and interactive work; workers must consume all three via
  `-Q celery,scrobbles,bulk`. The admin Celery page gained a queue
  stats header (total, queued, processing, failed/completed and
  per-task counts) backed by a new
  `GET /api/v1/admin/celery/queue` endpoint.
  ([`80203a9`](https://git.platypush.tech/blacklight/songhive/commit/80203a9fe63a9efe61aa673b65ea945190d5a7ee)).
- `frontend`: List headers now show exact entity totals — albums,
  artists, playlists and tracks display their total counts (playlist
  items read the `X-Total-Count`/`X-List-Offset` response headers).
  ([`6f5b5f0`](https://git.platypush.tech/blacklight/songhive/commit/6f5b5f0d592db9bfc2ca122abbc25a1822245655)).

### Fixed

- `profile`: The profile handle now renders and copies as the
  fully-qualified `@user@domain` form.
  ([`5238f05`](https://git.platypush.tech/blacklight/songhive/commit/5238f054d78e34b1ae9f628643410c6dd79a4759)).
- `scrobbling`: Now-playing status is re-fetched after login and after
  connect/save/disconnect in the scrobble settings, so reports no
  longer stay off for the whole session. `users.last_login` and
  `users.password_reset_expires_at` are also timezone-aware now,
  fixing Postgres rejecting naive/aware datetime mixing.
  ([`dd62341`](https://git.platypush.tech/blacklight/songhive/commit/dd6234165a287a3f660db068ef3f4ab19987a368)).

## 0.3.5

### Fixed

- `docker`: Compose deployment fixes — `config.toml` is now read
  straight from the project directory (bind-mounted at
  `/etc/songhive/config.toml`) rather than `volumes/config`, missing
  mount sources fail fast instead of creating root-owned
  directories, the `setup` service no longer needs
  `scripts/setup-volumes.sh`, and `SONGHIVE_*` values in `.env` (see
  the new `.env.example`) are injected into the containers.
  ([`42ba1b3`](https://git.platypush.tech/blacklight/songhive/commit/42ba1b362355df2c96345df0908e71c54f7c82a1)).

## 0.3.4

### Fixed

- `models`: Drop the redundant `insert_default` from `mapped_column`
  calls. Newer SQLAlchemy releases make Column `default` and
  `insert_default` mutually exclusive, which broke model imports on
  startup.
  ([`9a6150d`](https://git.platypush.tech/blacklight/songhive/commit/9a6150dbd57a064f0f36dca3d53233defc932e99)).

## 0.3.3

### Added

- `external`: Support for Jellyfin external libraries.

## 0.3.2

### Added

- `federation`: Cached remote entities merge into the main browse
  lists. Remote artists, albums, playlists and tracks render alongside
  local entries with a globe badge and origin domain, cluster under
  same-named local entities, and follow the list's search, collection
  filter and sort. Remote entries stay read-only for bulk
  edit/delete, unplayable remote tracks navigate to their remote page,
  and `/remote/objects` accepts the browse sort fields and
  offset-pages in lockstep with the local list's "Load More".
  ([`abf22d5`](https://git.platypush.tech/blacklight/songhive/commit/abf22d5f0fcf5fa295d25e79280e1a53f623dee8)).
- `stats`: Personal listening stats dashboard. New `/api/v1/stats`
  endpoints (top entities, plays timeline, genres timeline, release
  years and listening clock) back a new Stats view with ECharts
  visualizations and a range picker.
  ([`b1428f0`](https://git.platypush.tech/blacklight/songhive/commit/b1428f0777d2cecaba8687774673a669648dedc0)).
- `downloads`: Async bulk ZIP download archives. New
  `/api/v1/downloads` endpoints create, list, track and delete archive
  builds that run as Celery tasks under a Redis concurrency cap, and
  the UI gained a Downloads view, download actions and a `download`
  notification type.
  ([`2d63537`](https://git.platypush.tech/blacklight/songhive/commit/2d63537c5b5f219882c94bfc89ace1d4d2ccd55c)).
- `external`: Google Drive external library provider (Drive API v3)
  with OAuth or service account authentication — listing, streaming,
  hashing and optional write-back/rename/delete; OAuth scopes are
  derived from the provider config.
  ([`ba3ce7a`](https://git.platypush.tech/blacklight/songhive/commit/ba3ce7ab68fba977f8452f708b3fa673f6c685e5)).
- `external`: Dropbox external library provider. Ships with a
  reusable OAuth connect flow (begin/callback/claim routes, PKCE,
  pending state in Redis) that future OAuth providers can reuse,
  provider help metadata (console link, required/optional scopes) in
  the edit form, and proper `206`/`Content-Range` semantics for
  proxied external streams. External downloads now prefer the probed
  track MIME over the provider's extension guess, and audio-typed MP4
  payloads get their `ftyp` major brand normalized to M4A so remote
  content sniffers (e.g. Mastodon) classify them as audio instead of
  `video/mp4`.
  ([`9c7e8b6`](https://git.platypush.tech/blacklight/songhive/commit/9c7e8b6566586023fea3c37c8daaf850ea7caf8d)).
- `external`: WebDAV external library provider. External libraries
  can now live on WebDAV servers, with listing, HTTP range streaming,
  hashing and write-back support.
  ([`cd0921c`](https://git.platypush.tech/blacklight/songhive/commit/cd0921c61d9f715aeb395742cdfcf480d5bb340c)).

### Fixed

- `federation`: Audio tracks backed by external storage now federate
  correctly. `Audio`/`Note` objects, status attachments, track summaries
  and feed enclosures for external tracks previously advertised the HTML
  track page labeled as `audio/*` (or no playable URL at all); they now
  point to `/api/v1/tracks/{id}/download` and carry the provider's
  `size`/`bitrate`/`mediaType` metadata.
  ([`c27c191`](https://git.platypush.tech/blacklight/songhive/commit/c27c1912423712c2b86ca50f766ae86b6f331a21)).
- `api`: `GET /api/v1/tracks/{id}/download` no longer requires
  authentication for public tracks — the per-account rate limiter was
  replaced by user-or-IP limiting, so anonymous Fediverse media fetchers
  (e.g. Mastodon) can retrieve the bytes.
  ([`c27c191`](https://git.platypush.tech/blacklight/songhive/commit/c27c1912423712c2b86ca50f766ae86b6f331a21)).
- `federation`: Remote libraries and collections whose `Audio`/`Video`
  renditions have cached `Track` entities no longer appear empty —
  rendition rows fold onto their entity instead of being excluded from
  children listings.
  ([`c27c191`](https://git.platypush.tech/blacklight/songhive/commit/c27c1912423712c2b86ca50f766ae86b6f331a21)).
- `federation`: Remote actors with opaque ActivityPub ids — e.g. Mastodon
  4.6+ `…/ap/users/{numeric-id}` actor URIs — no longer display, route or
  prefill replies with their numeric id tail. Follower/follow-request
  cards, notifications, mentions, activity cards, remote replies/quotes,
  remote object permalinks and search results now use the cached actor
  document's `preferredUsername` (`user@domain`), and remote actor lookup
  resolves both the real handle and the numeric id tail against the
  follower/follow-request/actor-cache tables before WebFinger, fixing the
  404 profile pages and broken actor links first-time followers produced.
  ([`59db7a8`](https://git.platypush.tech/blacklight/songhive/commit/59db7a8792639b5b36863fdc285f041151881b09)).

## 0.3.1

### Added

- `federation`: Funkwhale-compatible federated music entities. Songhive
  now publishes `Artist`, `Album`, `Track`, `Audio` and `Library`
  ActivityPub documents (`/artists/{id}`, `/albums/{id}`,
  `/libraries/{id}` with `?page=N` collection pages and `/followers`,
  plus an implicit per-user library at `/users/{u}/library`), so
  Funkwhale and other Songhive instances can resolve, scan and follow
  local music entities. Conversely, remote Funkwhale/Songhive entities
  resolve through remote lookup into cached `remote_objects` resources
  (with embedded album/artist/track entities and first-page library
  contents), can be followed object-scoped
  (`POST/DELETE /api/v1/remote/objects/{id}/follow`) and saved to a
  user's collection (`item_type="remote"`), all without copying remote
  content into local music tables.
  ([`6ac7017`](https://git.platypush.tech/blacklight/songhive/commit/6ac701744602f33259c66b231c6a493634178704)).
- `federation`: Remote (federated) entities are first-class members of
  local collections. Collected/favorited remote objects surface in the
  artists/albums/tracks browse views through a bounded collection
  closure (a collected remote track also surfaces its cached album and
  artist). Remote tracks can be added to local libraries and playlists
  (`remote_object_ids`, with containers expanding to their cached track
  descendants), favorited (`POST/DELETE
  /api/v1/remote/objects/{id}/favorite`), and interacted with through
  the standard activity API — `POST /api/v1/remote/objects/{id}/activity`
  lazily materializes the `Activity` mirror that like/boost/reply/quote
  target. Remote rows carry a globe badge and their origin domain in
  lists. Remote resource pages show one nested level of children (an
  artist's albums carry their tracks), remote activity cards embed a
  linked summary of the mirrored object, and rendition rows
  (Funkwhale `Audio`/`Video` uploads) display the embedded track title
  and fold onto their `Track` entity in lists and memberships when both
  are cached.
  ([`4ec648b`](https://git.platypush.tech/blacklight/songhive/commit/4ec648b922a71ea2d5f549a49c2ff1314b3a24fb),
  [`0b64af6`](https://git.platypush.tech/blacklight/songhive/commit/0b64af6bedbdb3e7135a3ef7218e4084cb5d4ca7)).
- `scrobbling`: Remote (federated) tracks scrobble like local tracks.
  The web player reports plays of cached remote objects through
  `POST /api/v1/remote/objects/{id}/now-playing` (on play) and
  `POST /api/v1/remote/objects/{id}/listen` (at the listen threshold),
  which record a `listening_history` row keyed on `remote_object_id`
  and enqueue the same Last.fm/Libre.fm submissions — resolved from the
  remote object's metadata (plain track title, artist, album, duration)
  on the worker. Remote plays also appear in `GET /api/v1/history/`
  with an embedded remote object summary.
  ([`4ec648b`](https://git.platypush.tech/blacklight/songhive/commit/4ec648b922a71ea2d5f549a49c2ff1314b3a24fb)).
- `streams`: Server-side outputs and playback sessions. New `/outputs`
  CRUD+validate and `/playback` session/command routes manage named
  outputs through a pluggable provider framework (Icecast included),
  tracked over websockets.
  ([`f96978e`](https://git.platypush.tech/blacklight/songhive/commit/f96978ee13f5ad574a90d2a7f03b1285ac9a0ef2)).
- `streams`: Stream worker and output selection UI. A new
  `songhive stream-worker` process owns ffmpeg-to-Icecast pipelines —
  Redis output locking, control commands, autonomous queue
  advancement, listen recording and idle shutdown — while the player
  bar gained an output selector and an output management view, and
  playback persists after the controlling tab closes. Ships with a
  systemd unit and a docker-compose service.
  ([`707edde`](https://git.platypush.tech/blacklight/songhive/commit/707edde7639f45d3d17ddf52ca96ca00abcec523)).
- `streams`: Native HTTP mount outputs and session volume control.
  Outputs can serve a plain HTTP stream at `/streams/<mount>` via
  Redis fan-out (with buffering, lag and listener caps), playback
  session volume is persisted and pushed to workers/drivers, and the
  outputs API and UI expose provider labels and stream URLs.
  ([`78e9b8f`](https://git.platypush.tech/blacklight/songhive/commit/78e9b8fda7ef67d5bbfb4e2ed1b0ec4bc03e28c9)).
- `streams`: Snapcast output provider — outputs can stream to a
  Snapcast sink over FIFO/TCP with snapserver listener counting.
  Remote output hosts (Icecast and Snapcast TCP) are restricted by a
  configurable allowlist, and running drivers reload when an output's
  config is updated.
  ([`6d55a30`](https://git.platypush.tech/blacklight/songhive/commit/6d55a3062547018ddc2a29e24bdff02f1ffe8d6e)).
- `notifications`: Web Push notifications. Users can enable browser
  push from their profile; subscriptions register through new
  push-config/subscription API routes and a service worker handles
  delivery. Admins generate VAPID keys with a new CLI command.
  ([`b075a19`](https://git.platypush.tech/blacklight/songhive/commit/b075a1984845facb0d276c7fcf438a3b01451a1b)).

### Fixed

- `streams`: Kept Icecast listeners alive across pause/resume — the
  pause silence generator now runs in realtime (it previously flooded
  the encoder and dropped lagging listeners), and the decoder
  restarts on resume instead of leaving silence running.
  ([`7aaf1b0`](https://git.platypush.tech/blacklight/songhive/commit/7aaf1b047f3f34f1d63ef5bc3e0e0297e1fbee4f)).
- `profile`: Fixed the profile page overflowing on small viewports.
  ([`a946abe`](https://git.platypush.tech/blacklight/songhive/commit/a946abed290bd34f7e2f89ecbae9eb131c7b230a)).

### Changed

- `cli`: Unified the root argument parser — `songhive --help` now
  lists subcommands at every level, and a subcommand must be the
  first argument (server options before it are rejected).
  ([`3ffa718`](https://git.platypush.tech/blacklight/songhive/commit/3ffa718fa0b560a81eec687c0e3bd08c5ad39799)).

## 0.3.0

### Added

- `external`: S3 external library provider. External libraries can now
  live on S3-compatible storage, with presigned or proxied streaming,
  hashing and sync operations. Redacted secrets are preserved on
  config PATCH, and an external library's visibility is propagated to
  the synced tracks. ([`e811c8b`](https://git.platypush.tech/blacklight/songhive/commit/e811c8bd68542f177cbd070a6b0ed6456d68ecca)).
- `external`: SFTP external library provider, backed by `asyncssh`,
  with streaming, hashing and mutations, plus a new UI provider
  template. ([`641f862`](https://git.platypush.tech/blacklight/songhive/commit/641f862392af11414fe2d455b38e1cbc6e148231)).
- `auth`: Two-factor authentication with TOTP and WebAuthn. Login
  returns an MFA challenge when 2FA is enabled; enrollment, recovery
  codes and MFA login are managed from the new profile Security tab,
  and admins can clear a user's 2FA via the admin UI or CLI.
  ([`f68c57b`](https://git.platypush.tech/blacklight/songhive/commit/f68c57b4ecdf9f3b9c351c944710d7390a9c50aa)).
- `podcasts`: Podcast support — follow/unfollow podcasts from RSS
  feeds, import/export subscriptions to/from OPML, and automatic
  refresh via Celery tasks.
  ([`9a4d866`](https://git.platypush.tech/blacklight/songhive/commit/9a4d866b2efb399bb5c4c3fb63c85121e93a7cad)).
- `podcasts`: Track played episodes with per-user play marks and
  unplayed stats. Podcasts expose `unplayed_count` and
  `latest_episode_at` with search/sort, the UI shows unplayed badges
  and an episode played toggle, and episodes are marked played from
  the player at the listen threshold.
  ([`943182d`](https://git.platypush.tech/blacklight/songhive/commit/943182d53beed37b321d050407ea4e7d97fe5c1b)).
- `podcasts`: GPodder subscription sync and upstream feed discovery.
  Sync configurations can be managed and triggered from a new profile
  tab, subscription changes are recorded for bidirectional sync, and
  podcasts advertise their upstream RSS feed via a
  `<link rel="alternate">` head tag.
  ([`676367d`](https://git.platypush.tech/blacklight/songhive/commit/676367db70317bf463821724a0912a4583f17c83)).
- `playlists`: Podcast episodes can now be added to playlists, with
  mixed add/remove/reorder APIs, episode-aware playlist stats and RSS
  feeds, and add-to-playlist/bulk actions in the UI.
  ([`c2ff7c7`](https://git.platypush.tech/blacklight/songhive/commit/c2ff7c7846b95035bfbb493ec0139995e56e0f99)).
- `collections`: Users can save/remove items to their collection, and
  browse APIs accept a `collection=` filter with an `in_collection`
  flag; frontend lists and entity actions gained save/remove actions.
  ([`0c69d00`](https://git.platypush.tech/blacklight/songhive/commit/0c69d002eac22886871b58dd7f5883322c45a06e)).
- `scrobbling`: scrobble plays to Audioscrobbler-compatible services
  (Last.fm and Libre.fm). The instance registers an API key pair per
  service under `[scrobbling]`; users connect their account from
  `/settings?tab=scrobbling` (the service password is exchanged for a
  session key via `auth.getMobileSession` and stored Fernet-encrypted —
  never persisted or returned). `track.updateNowPlaying` is submitted
  on explicit play reports — the web player posts
  `/api/v1/scrobbling/now-playing/{track}` on its first `play` event,
  Subsonic clients use `scrobble.view?submission=false`; stream and
  download requests never count as plays since clients prefetch audio
  they may never play — and `track.scrobble` fires once a
  play crosses the user's configured thresholds — `min_seconds` elapsed
  or `min_percent` of the duration, whichever first (defaults 30s /
  25%). All submissions run through Celery tasks (`tasks/scrobbling.py`)
  with Redis deduplication, so third-party latency or duplicate
  listen-report paths never affect playback. The same thresholds drive
  the web player's listen reporting and the Tornado stream handler's
  server-side listen threshold (`/api/v1/scrobbling/` exposes them).
- `moderation`: Mastodon-style moderation for actors and instances.
  Users can mute (one-way hide) and block (reciprocal hide, no
  interaction, no delivery, severs follows) local and remote actors from
  profile pages, and manage both lists under `/settings?tab=moderation`.
  Admins can limit (follows require approval, activity only reaches
  existing followers — with a "limited by the moderators" notice and
  explicit "show anyway" reveal on the profile) and suspend (no
  interaction or delivery, all local follows severed, all content
  hidden) actors, and defederate or
  restrict instances to followers-only delivery — all with optional
  reasons, audited via `moderation.<verb>` `AuditLog` entries, and
  manageable from `/admin/moderation`. Database instance policies layer
  over the configured `federation.allowed_instances`/`blocked_instances`
  lists and are published on the Mastodon-compatible
  `GET /api/v1/instance/domain_blocks` endpoint (`defederate`→`suspend`,
  `followers_only`→`silence`). New endpoints: `users/me/mutes|blocks`,
  `admin/moderation/users`, `admin/moderation/instances`; profile
  payloads expose `muted`/`blocked`/`limited`/`suspended` flags and the
  UI shows matching badges. See `docs/001-moderation/`.
- `reports`: Mastodon-style user reporting. Profile pages (local and
  remote) offer a "Report" action that files a report against the
  account — by username, `@user@domain` handle or actor URL — with a
  reason and optional comment, stored with the reported account's
  canonical actor URL. For remote actors, an optional "forward" tickbox
  delivers an ActivityPub `Flag` activity to the reported account's home
  instance. Every active admin receives an in-app `report` notification
  (new notification type, link straight to the reports queue) and the
  `/admin/reports` review UI now shows the reporter's username, the
  canonical actor URL and whether the report was forwarded.
- `server`: Fixed single-flight request handling under Tornado — the
  `WSGIContainer` bridging FastAPI via `a2wsgi` now runs on an explicit
  `ThreadPoolExecutor` instead of the Tornado event-loop thread. The
  previous setup serialized all API requests and deadlocked outbound
  signed federation fetches: a remote instance resolving our `keyId`
  (e.g. during actor lookup) could never be served its fetch-back while
  the loop was busy inside the triggering request, so lookups of remote
  actors/objects on instances that hadn't cached our key timed out
  unconditionally — and stalled every other request meanwhile.

### Fixed

- `settings`: Fixed the CSS max-width scope of the settings page.
  ([`19478e6`](https://git.platypush.tech/blacklight/songhive/commit/19478e6f8402c2ec78b909b805e2b3d808b9f4c0)).
- `admin`: Fixed moderation forms layout on smaller viewports.
  ([`3cc5ed4`](https://git.platypush.tech/blacklight/songhive/commit/3cc5ed4b94bfd05112574b5bff82d6ba872da930)).

### Changed

- `docs`: Extended the README with screenshots, expanded feature
  descriptions and documentation of user-facing configuration sections,
  and added documentation about the mopidy-songhive extensions.
  ([`a15f275`](https://git.platypush.tech/blacklight/songhive/commit/a15f275073f723914280e63d8d2d1786f746e747),
  [`928af75`](https://git.platypush.tech/blacklight/songhive/commit/928af757865285a528d1c701cbb8ebac41084861)).

## 0.2.0

### Added
- `federation`: Explicit remote content discovery — look up remote actors
  (`@user@domain`), activities and resources by handle or URL from the
  search page. Lookups are dereferenced through a new SSRF-guarded fetcher
  (`federation/fetch.py`: scheme/IP/DNS checks, per-hop redirect
  revalidation, 1 MiB body cap, per-hop HTTP signatures), filtered by the
  instance allow/block lists, and gated by the new `remote_search_access`
  setting (`disabled`/`authenticated`/`public`, default `authenticated`,
  admin-editable). Remote objects cache in the new `remote_objects` table
  with tombstones for 404/410/Delete; content objects materialize as
  `entity_type="remote"` activities renderable through the existing
  activity views and interactions. New `/api/v1/remote/*` endpoints
  (`lookup`, `actors/{handle}`, `actors/{handle}/activities`,
  `objects/{id}`, `{kind}/{id}`) and SPA routes (`/@user@domain`,
  `/activities/@user@domain/{id}`, `/remote/{kind}/{id}`); aggregate
  search surfaces a cached-only `remote` section plus a
  `remote_available` flag — it never triggers network fetches. For
  `https://` URLs and `@user@domain` handles the search-bar suggestions
  offer a "See … on the Fediverse" entry that runs the explicit lookup.
  Local-domain inputs (`https://instance/…` URLs, `@user@local` handles)
  resolve straight to their SPA route — object permalinks
  (`/users/{u}/objects|statuses/{id}`) map through the local track and
  activity tables — instead of being rejected.
  ([`ff68a8a`](https://git.platypush.tech/blacklight/songhive/commit/ff68a8a662f27039a17fd9248be8586ec14fe108))
- `federation`: Per-user follower approval policy (`accept`, `manual`,
  `reject`; default `accept`), configurable from `/settings` and PATCHed
  via `followers_approval` on `/api/v1/users/me`. `manual` holds incoming
  `Follow` activities as pending requests in pubby's
  `federation_follow_requests` storage and flags the resulting
  notification with `follow_request_pending`, so requests can be approved
  or declined straight from the notification body or from the owner-only
  "Requests" tab on `/@{username}/followers` — backed by the new
  `GET /api/v1/users/me/follow-requests` and
  `POST .../follow-requests/accept|reject` endpoints, whose `Accept`/
  `Reject` replies are delivered through the `deliver_activity` task.
  `reject` answers requests with `Reject` automatically and stores
  nothing. Actor documents advertise `manuallyApprovesFollowers` (and the
  Mastodon-compatible account sets `locked`) while the policy is `manual`.
  Requires a pubby release that ships `FollowPolicy`, `FollowRequest`
  storage and the `accept_follow_request`/`reject_follow_request`
  helpers (local `pubby>=0.3.8` checkouts built from source include
  them).
  ([`862e453`](https://git.platypush.tech/blacklight/songhive/commit/862e453c6e179b2a6c2b6b1aad911e20573a4289))
- `api`: Aggregate collection statistics. New `GET
  /api/v1/artists/{id}/stats`, `/albums/{id}/stats`,
  `/playlists/{id}/stats` and `/libraries/{id}/stats` endpoints return
  `track_count`, `album_count` (artists) and `total_duration` (albums,
  playlists) computed with SQL `COUNT`/`SUM` queries filtered by the
  caller's access rights, so totals reflect only visible content and
  detail pages don't have to load every track.
  ([`a724c8e`](https://git.platypush.tech/blacklight/songhive/commit/a724c8e77a83ef4b25019aec973db5c0ab6d8ab2))
- `frontend`: Artist, album, playlist and library detail pages now show
  their aggregate stats in the header — track count, album count and
  total duration — via a shared `CollectionStats` component loaded
  asynchronously from the new stats endpoints, and refreshed when tracks
  are removed from the collection.
  ([`a724c8e`](https://git.platypush.tech/blacklight/songhive/commit/a724c8e77a83ef4b25019aec973db5c0ab6d8ab2))
- `frontend`: Allow searching for hashtags prefixed by "#" on the search page,
  and add tags autocomplete both to the search bar and the composer component.
  ([`e126263`](https://git.platypush.tech/blacklight/songhive/commit/e126263405c55cf9b764992ee771a1a870bb2b4d))
- `api`: Link preview cards for activity posts — the first bare URL in a post
  (mentions and hashtags excluded) is fetched in the background and cached per
  URL, preferring OpenGraph metadata with `<title>`/domain fallbacks, and
  rendered on the activity card. Controllable per instance and per user.
  ([`24338ef`](https://git.platypush.tech/blacklight/songhive/commit/24338efc6fcc191e29253b786004a4e69279b93e))
- `frontend`: Audio attachments on activity cards and remote replies render in
  a styled `ActivityAudioPlayer` — artwork, title/artist/album, seek, volume —
  with "Play in player" and "Add to queue" actions that hand the track to the
  persistent player bar: local attachments resolve through the tracks API,
  federated audio streams its media URL directly as a `remote` queue track
  (skipped in listen history, no local track links). Embedded players pause
  each other and the global player so only one source plays at a time.
  ([`cfb7ffa`](https://git.platypush.tech/blacklight/songhive/commit/cfb7ffa549e93692dd9697aa4d51a2cbe5ff3a34))
- `meta`: The SPA shell now carries entity-specific OpenGraph and
  semantic tags — `og:*` metadata, `rel="tag"`/`rel="author"` links,
  `music:*` relations and `fediverse:creator` — for tracks, albums,
  artists, playlists, libraries, genres, tags and users, honoring ACL
  visibility. The backend serves `index.html` through its fallback
  route (nginx now proxies all non-streaming requests to it), so
  crawlers and link unfurlers get real metadata on entity pages.
  ([`912ec40`](https://git.platypush.tech/blacklight/songhive/commit/912ec40bd8058f377d31b35f22e85b005fd0ed2d))
- `search`: Mention autocomplete can now match remote actors —
  `GET /api/v1/search?remote_users=1` merges accounts cached in pubby's
  follower/actor tables as `user@domain` handles, and the composer
  accepts `user@domain` mention queries resolved through WebFinger.
  ([`f8c33f0`](https://git.platypush.tech/blacklight/songhive/commit/f8c33f0b2b9e2048657219edb690ef88385affa6))
- `ui`: Keyboard navigation for search suggestions — ArrowUp/ArrowDown
  highlight entries and Enter selects, wired into both the search bar
  and the composer's suggestion pickers.
  ([`3167e17`](https://git.platypush.tech/blacklight/songhive/commit/3167e176916f33ed6289fef8f6a0d15b36c0f32e))
- `activity-card`: The embedded audio player gained a download action.
  ([`96120f7`](https://git.platypush.tech/blacklight/songhive/commit/96120f7701d71c9453d23e641376a829a430c85c))
- `users`: Profile visibility (`public`/`local`/`private`, default
  `public`) controls directory listings — `GET /api/v1/users` and the
  users section of search show `local` profiles only to authenticated
  callers and never list `private` ones; selectable from `/settings`.
  ([`d1695e7`](https://git.platypush.tech/blacklight/songhive/commit/d1695e7268f47393704ae45f4eab83300e764185))
- `webmentions`: Webmention support — a `/webmentions` receiver
  materializes incoming mentions as activities and notifies owners,
  while outgoing mentions for public local activities and interactions
  are discovered and delivered; h-entry source pages are served at
  `/webmentions/source/{activity_id}`.
  ([`13b68ad`](https://git.platypush.tech/blacklight/songhive/commit/13b68ad9f9efaafb00612cceee7972a85e441b00))
- `home`: The home page is reworked into Music/Activity tabs backed by
  a new `GET /api/v1/timeline` endpoint (scopes, modes, keyset
  pagination) and audience-specific shelves. Adds a public instance
  stats endpoint gated by `public_stats_enabled`, and a
  `single_user_username` setting that redirects anonymous `/` visitors
  to that user's profile.
  ([`d0b0108`](https://git.platypush.tech/blacklight/songhive/commit/d0b01084d64dbd483fca779b20de7faaa7a4272f))
- `browse`: An "Only mine" toggle filters the album, artist, track,
  library and playlist lists to content owned by the caller — artists
  through the new `owner_username` list filter.
  ([`d97928c`](https://git.platypush.tech/blacklight/songhive/commit/d97928c3ae0a775ce94fa6635731114c9080db8c))
- `share`: The share dialog can now expose and copy a public track's
  direct download URL alongside its page URL.
  ([`7d1303a`](https://git.platypush.tech/blacklight/songhive/commit/7d1303a079c4fede78bb42d4fd8c2c248ce29268))
- `meta`: Single-user instances advertise `rel="me"` — injected `<link>`
  elements plus a `Link` response header on `/` (including the
  single-user redirect) pointing at the configured user's profile.
  ([`91c7ec1`](https://git.platypush.tech/blacklight/songhive/commit/91c7ec1bed7ec5558c913dbc898dcaf6d4bf6800))
- `statuses`: Audio attachments can be imported into the library at
  post time — `audio_import` options on statuses, replies, quotes,
  edits and publishes, an `import_audio=false` upload flag to defer the
  import, and composer UI to pick the target library.
  ([`312b2e0`](https://git.platypush.tech/blacklight/songhive/commit/312b2e0257a2a5d9a05b15582c3a9fa4c78cc0e2))
- `mentions`: A persistent mentions archive — mentions from local
  activities, the ActivityPub inbox and Webmentions are recorded and
  listed through `GET /api/v1/mentions/` (source/visibility filters,
  pagination) and a new `/mentions` view.
  ([`2582b7f`](https://git.platypush.tech/blacklight/songhive/commit/2582b7fc3598e51552a640bbbbee8364fcdd5520))
- `federation`: Outbound follows — local users can follow local and
  remote actors (`Follow`/`Undo(Follow)` delivery, follow/unfollow and
  listing endpoints), and inbound remote activities are only
  materialized for followed actors. Adds a remote-activity cache prune
  task with admin endpoint, CLI command and retention config knobs.
  ([`8acea4a`](https://git.platypush.tech/blacklight/songhive/commit/8acea4aab5491d30ad38c173fbb32d213145478f))
- `subsonic`: Subsonic/OpenSubsonic API compatibility — a pluggable
  adapter framework mounts `/rest` endpoints (auth, browsing,
  streaming) so Subsonic clients can use the instance.
  ([`6178e65`](https://git.platypush.tech/blacklight/songhive/commit/6178e65f9dcf50265223ed922b92210a1ae52dab))
- `share`: Embed snippets for public entities — the share dialog's new
  Embed tab generates `<audio>`/HTML, Markdown, `<script>` widget and
  `<iframe>` snippets rendered by the standalone `/embed/:type/:id`
  route, with `postMessage`-based iframe auto-resizing.
  ([`9608b0c`](https://git.platypush.tech/blacklight/songhive/commit/9608b0ccbbfc007af16e170d1fadc5f80d25a357))
- `federation`: Inbound `Announce` boosts are materialized as
  activities — unknown boosted objects are dereferenced and cached,
  `Undo(Announce)` retracts them, and boost counts/listings deduplicate
  materialized rows against stored pubby interactions.
  ([`01b8e6f`](https://git.platypush.tech/blacklight/songhive/commit/01b8e6feee11c5f449dbec5b1dfc563f7afd62af))
- `feeds`: RSS/Atom feeds under `/feeds` for users, entities, artists,
  collections, tags and genres, with `rel="alternate"` discovery links
  injected server-side and a Feed button in the UI — gated by the feeds
  config and the requester's ACL.
  ([`101b593`](https://git.platypush.tech/blacklight/songhive/commit/101b5930e97739ce522920764f1f8278818975cb))
- `federation`: Activity subscriptions now cover remote actors — the
  profile bell on `/@user@domain` pages subscribes to their posts (and
  follows them so activities keep arriving), fanning out `activity`
  notifications for remote-authored activities.
  ([`f304945`](https://git.platypush.tech/blacklight/songhive/commit/f30494592c62ef948ed3e6b17de398edcf4052b5))
- `audit`: Audit target types are canonicalized into an
  `AuditTargetType` enum enforced by `audit.log_action`, and
  `GET /api/v1/admin/audit/target-types` feeds the admin audit-view
  filter options.
  ([`17eb603`](https://git.platypush.tech/blacklight/songhive/commit/17eb60365ee4c5123f53f92b1f78f4b7b0310e29))

### Changed

- `federation`: Remote fetch timeout raised from 10s to 20s and made
  configurable via `federation.fetch_timeout_seconds` (env
  `SONGHIVE_FEDERATION__FETCH_TIMEOUT_SECONDS`, `config.toml`, or the
  admin settings UI; 1–300s, applied per outbound request hop to
  WebFinger, actor and object dereferencing).
  ([`ff68a8a`](https://git.platypush.tech/blacklight/songhive/commit/ff68a8a662f27039a17fd9248be8586ec14fe108))
- `federation`: Track `Audio` attachments now carry structured
  `songhive:trackTitle`/`artistName`/`albumName`/`trackUrl` keys plus a
  standard `image` entry with the cover art, so music-aware consumers can
  render a rich player instead of guessing at the flat `name` label.
  ([`cfb7ffa`](https://git.platypush.tech/blacklight/songhive/commit/cfb7ffa549e93692dd9697aa4d51a2cbe5ff3a34))
- `history`: History entries now include the track's cover `image_url`,
  surfaced through the home shelves.
  ([`72bec4d`](https://git.platypush.tech/blacklight/songhive/commit/72bec4d31edf026cddff0792772b901742144d03))
- `home`: Activities list layout on small screens — full-bleed negative
  side margins on mobile (restored at ≥768px) and no right-aligned
  controls.
  ([`571734d`](https://git.platypush.tech/blacklight/songhive/commit/571734d0a8fc8e86f1864d803336b6d75c679cc9))
- `tags`: Normalized the center margin of activity results under
  `/tags`.
  ([`31df41c`](https://git.platypush.tech/blacklight/songhive/commit/31df41c7f129322c7ba6c36c7715e28b4550b54b))
- `ui`: Thinner scrollbars.
  ([`e3a318f`](https://git.platypush.tech/blacklight/songhive/commit/e3a318fbf61eda6ee7765aed8a626d6bb51ca92d))

### Fixed

- `server`: Fixed single-flight request handling under Tornado — the
  `WSGIContainer` bridging FastAPI via `a2wsgi` now runs on an explicit
  `ThreadPoolExecutor` instead of the Tornado event-loop thread. The
  previous setup serialized all API requests and deadlocked outbound
  signed federation fetches: a remote instance resolving our `keyId`
  (e.g. during actor lookup) could never be served its fetch-back while
  the loop was busy inside the triggering request, so lookups of remote
  actors/objects on instances that hadn't cached our key timed out
  unconditionally — and stalled every other request meanwhile.
  ([`ff68a8a`](https://git.platypush.tech/blacklight/songhive/commit/ff68a8a662f27039a17fd9248be8586ec14fe108))
- `api`: `HEAD` requests are served as bodyless `GET` responses instead
  of 405s — the bodies previously emitted for `HEAD` made the
  Tornado/a2wsgi bridge raise `HTTPOutputError`, surfacing as 502s to
  crawlers probing pages and `og:image` URLs.
  ([`d322cef`](https://git.platypush.tech/blacklight/songhive/commit/d322cef071c5db0f34f950b3ae69448b6f621883))
- `federation`: Unpublished tracks now serve the SPA to mixed-`Accept`
  clients (ActivityPub + `text/html`, e.g. card crawlers) instead of
  404ing; pure ActivityPub dereferences still get a 404.
  ([`8a8fc2b`](https://git.platypush.tech/blacklight/songhive/commit/8a8fc2b079fa2cac6d6b5bb0c72346ec3d178fdf))
- `webmentions`: Remote fetches now go through the library's
  SSRF-guarded fetcher (per-hop redirect revalidation, streamed body
  cap, local-target exclusion), and transient request errors are
  re-raised so Celery `autoretry_for` applies instead of silently
  dropping accepted mentions.
  ([`4816e86`](https://git.platypush.tech/blacklight/songhive/commit/4816e861692ac154dfb8c4f2c26032c426303a89))
- `api-tokens`: Revoked token names can be reused — recreating a
  revoked token rotates its `jti` and replaces the row in place, while
  reusing an active name is rejected with 409.
  ([`5ab455b`](https://git.platypush.tech/blacklight/songhive/commit/5ab455b4955c27c9705eb72d57dd2748935b4da2))
- `library`: Library and playlist cards now display the owner when it
  isn't the viewer.
  ([`c5cc5b8`](https://git.platypush.tech/blacklight/songhive/commit/c5cc5b8b339f6117c29e69ea18f06b0667a33058))

## 0.1.4

### Added

- `federation`: object-scoped follows (FEP-efda "followable objects") —
  remote actors can `Follow` a local object rather than an actor, the
  pattern Friendica uses for thread subscriptions (`Follow` on the
  thread's root item). Pubby stores these rows scoped to the object's
  URL, so they never count as actor followers; `Follow`s targeting
  remote actors or objects are now dropped without an `Accept`. Public
  activities fan out to followers of the activity's own object and every
  in-reply-to ancestor (`resolve_audience`), and newly materialized
  public remote replies and quotes are relayed to thread subscribers —
  forwarded verbatim and signed by the nearest local ancestor's owner or
  the instance actor. Served object documents advertise their
  `followers` collection, dereferenceable at
  `GET /users/{username}/objects/{object_id}/followers`. Object-scoped
  follows create a `follow` notification only for the object's owner,
  with `target_*` payload fields describing the followed object.

## 0.1.3

### Added

- `federation`: ActivityPub quote support, incoming and outgoing
  (FEP-044f/0449). Published objects advertise
  `interactionPolicy.canQuote` with public automatic approval — including
  objects published before this change, restamped at serve time — so
  Mastodon's Quote action is enabled on Songhive posts. Incoming
  `QuoteRequest` activities are auto-approved by pubby's inbox processor
  (`auto_approve_quotes`), which stores a `QuoteAuthorization` and answers
  `Accept`; the authorization document is dereferenceable at
  `GET /users/{username}/quote_authorizations/{id}` for per-user actors.
  The quoted post's owner gets a `quote` notification when the request
  arrives — even if the quote's own `Create` never federates back — and
  request/Create deliveries deduplicate into a single notification whose
  payload is enriched as more of the quoting note becomes known.
  Inbound quote posts are materialized into `Activity` rows like replies
  (public, or `mentioned` when addressing a local user) and kept current
  by `Update`/`Delete`; the `RE:` quote fallback remote servers embed
  (`quote-inline` elements, bare `RE: <url>` tails) is stripped from
  stored content, and `quote`/`quoteUri`/`quoteUrl`/`_misskey_quote`
  fields are all recognized.
- `activities`: quoting a post from Songhive — `POST
  /api/v1/activities/{id}/quote`, a separate Quote action with its own
  counter on each card, and a `StatusComposer` for the quote's optional
  text, media, tracks and visibility — records a local `quote` activity
  whose `Note` carries `quote`/`quoteUri`/`quoteUrl`/`_misskey_quote`,
  notifies the quoted author, and federates like a reply. Quoting a
  remote post sends a FEP-044f `QuoteRequest` to its author's inbox
  before the `Create` fan-out; the answering `Accept` stamps the issued
  `QuoteAuthorization` onto the stored quote (and a local quote of a
  local post self-issues one). Mentioned actors are now addressed in
  `to` on public and followers posts, matching Mastodon/Akkoma
  addressing. `GET /api/v1/activities/{id}/quotes` lists local and
  remote quotes together; `ActivityResponse` carries `quote_count`;
  quotes appear on `/@{user}/posts` like boosts.
- `federation`: any signed-in user can now share a public track to the
  fediverse from the share dialog's Fediverse tab, not just the track's
  owner. The share is published as a `Create(Note)` post attributed to the
  sharing user's own actor — the post-type picker is locked to `Note` for
  non-managers, since republishing the canonical `Audio` object
  (`object_type=audio`, which re-mints `Track.federation_object_id`)
  remains restricted to the track's owner and admins. A `Note` share's
  embedded `Audio` attachment now links the canonical object under the
  *track owner's* actor URL so it still dereferences when someone else
  published the share, and `PATCH`/`DELETE /api/v1/activities/{id}` now
  also accept the activity's author (`owner_user_id`), so a share's
  publisher can edit or retract it without manage rights on the track.
- `instance`: contact and staff discovery. The `/about` page now lists the
  instance's active admin accounts (avatar, display name and
  `@user@domain` handle when federation is enabled, linked to their
  `/@{username}` profile page) plus an optional configured contact person
  (name, JS-masked email revealed on click, and URL). The contact is set
  via `federation.contact_name` / `contact_email` / `contact_url` in
  config.toml (or the `SONGHIVE_FEDERATION__CONTACT_*` env vars), and is
  also editable at runtime through the `instance_contact_*` admin
  settings. `GET /api/v1/instance` and `/api/v2/instance` now expose
  `staff_accounts`, the configured `contact` details, `email`, and a
  Mastodon-shaped `contact_account` for the first admin; the NodeInfo
  documents (`/nodeinfo/2.0`, `/nodeinfo/2.1`, `*.json` aliases) carry the
  same information in `metadata` (`nodeName`, `nodeDescription`,
  `maintainer`, `staffAccounts`) following PeerTube/Friendica conventions.

### Fixed

- `notifications`: like/boost/quote/reply/share action text now names the
  interacted entity — "liked your track", "boosted your album",
  "replied to your playlist", "shared an album with you" — instead of
  always saying "post" or "a track". `Audio` objects and resolved
  `item_type`s map to their entity kind; `Note` objects and unresolved
  remote objects keep the "post" wording.
- `activities`: like/boost cards in feeds now embed the reacted content —
  the full `ActivityCard` for `Note` objects and the compact item card for
  `Audio` — fetched through a shared cache, with an "unavailable"
  placeholder when the target cannot be loaded. Their timestamp and
  copy-link now point at the reacted object (`object_url`) instead of a
  broken user-object URL, and `ActivityResponse` exposes `object_url` /
  `object_type` plus `can_interact: false` on reaction types. Reaction
  cards no longer offer Edit (they have no text payload — `PATCH` returns
  422), and Delete retracts the caller's own like/boost (`Undo` federates
  to the inboxes the reaction reached) instead of trying to delete the
  target.
- `notifications`: like/boost notifications now link the actor name to the
  actor's profile (or remote actor URL) and the "liked/boosted your post"
  text separately to the reacted activity's page, instead of linking the
  whole line to the containing entity. Notifications carry the reacted
  activity's `object_activity_id`, ActivityStreams `object_type`, and
  `object_page_url`: likes/boosts on `Note` objects embed the real
  `ActivityCard` (fetched via the new `GET /api/v1/activities/{id}`)
  rather than a track card, `Audio` objects keep the track card, and
  reactions on standalone statuses no longer produce broken `/users/{id}`
  card links. Failed activity fetches fall back to the item card or the
  actor card.
- `federation`: deliveries to the shared inbox (`POST /ap/inbox`, the
  `sharedInbox` endpoint advertised by the instance actor) now flow
  through the same asynchronous `process_incoming` pipeline as per-user
  inboxes instead of ending at Pubby's synchronous interaction storage —
  which silently dropped non-public `Create`s. Local recipients are
  resolved from the activity's audience (`to`/`cc`/`bto`/`bcc`, `Mention`
  tags, string `object` targets, `inReplyTo`/quote targets and the owners
  of targeted local objects), so a remote mentioned-only reply now
  produces the same reply/mention notifications and thread entries as a
  local one. Signature verification and domain allow/block checks are
  preserved. A verified `Delete` of the remote actor itself received on
  the shared inbox now also retracts every follow record the actor left
  on local users — Pubby's built-in retraction only covers the actor the
  processor is bound to (the instance actor for shared-inbox traffic).
- `activities`: admin accounts no longer bypass `mentioned` and
  `private` activity visibility — in `can_view_activity`, the activity
  list filter and `reply_count` alike, restricted replies stay confined
  to their owner and named audience for every viewer, authenticated or
  not.
- `frontend`: Track lists no longer show bulk-action controls when bulk
  mode is disabled (`bulkMode=false`).
  ([`d03829e`](https://git.platypush.tech/blacklight/songhive/commit/d03829e255424ab889c63caefe98ceae8dc85348))
- `activities`: Activity cards now show the reply/boost/like counters to
  anonymous viewers — the action buttons stay disabled when logged out,
  but the counters remain clickable to browse replies and actor lists.
  ([`8baa8ff`](https://git.platypush.tech/blacklight/songhive/commit/8baa8ffdb575d3c589141437331e06af31d987c7))
- `api`: Artist list and search results are now filtered by track/album
  access for non-admin users — artists only reachable through private or
  local-only content no longer leak to viewers without a share grant.
  ([`0c748ca`](https://git.platypush.tech/blacklight/songhive/commit/0c748ca9b2be5b8bcf4050ed7fc0a4e3e18d9889))
- `acl`: Album covers and artist images can now be downloaded when the
  caller's access comes through a shared track or album — file access is
  derived from the shared content instead of requiring direct rights on
  the file's own entity.
  ([`d139f52`](https://git.platypush.tech/blacklight/songhive/commit/d139f524a42a292f585fa92f7e4d18fec068caca))

### Added

- `activities`: Mastodon-style activity interactions. `POST
  /api/v1/activities/{id}/boost` records an `Announce` and `POST
  /api/v1/activities/{id}/reply` a `Create(Note)` carrying `inReplyTo`,
  both attached to the target's entity, inheriting (or narrowing) its
  visibility, notifying the target's owner, and federating best-effort —
  likes and boosts additionally resolve the remote target author's inbox.
  `GET /api/v1/activities/{id}/likes`, `/{id}/boosts` and `/{id}/replies`
  list the known interactors and replies, merging local `Activity` rows
  with confirmed remote interactions from Pubby's
  `federation_interactions` storage. `ActivityResponse` now reports
  `like_count`, `boost_count`, `reply_count`, the requester's `liked` /
  `boosted` state, and a `can_interact` flag. `ActivityCard` exposes a
  reply/boost/like action bar with counters to authenticated users: the
  icons perform the action, the like/boost counters open a modal listing
  the known interactors, and the reply counter expands the known replies
  (local ones as nested cards, remote ones from their federated objects)
  plus a reply composer. `DELETE /api/v1/activities/{id}/like` and
  `/{id}/boost` retract the caller's reaction — the like/boost icons act
  as toggles — removing the produced notification and federating an
  `Undo(Like)`/`Undo(Announce)` to the inboxes the reaction reached.
- `activities`: inbound remote replies are materialized as
  `source_type="remote"` `Activity` rows (`federation/incoming.py`, wired
  into `process_incoming`), so they render as full `ActivityCard`s with
  the standard action bar instead of read-only compact entries.
  `Create` replies to known activities are stored — guarded by pubby's
  `strict_attribution`/`validate_attribution` `attributedTo`/host checks
  — linked through
  `in_reply_to_activity_id`, carrying the remote content, mentions and
  hashtags. Publicly addressed replies keep the entity-clamped `public`
  visibility; non-public replies (direct messages, followers-only) are
  stored with `mentioned` visibility when they address a known local
  user — through `to`/`cc` addressees or `Mention` tags — so only the
  addressed audience sees them in the thread. Inbound `Update` revises
  them (materializing replies whose `Create` was missed, degrading
  replies that lose their public audience to `mentioned`) and `Delete`
  soft-deletes them for the recorded author only. Liking or
  boosting one delivers the `Like`/`Announce` to the remote author's
  inbox, and replying to one sets `inReplyTo` to its remote object id and
  mentions the remote author. Reply counts and the replies listing
  deduplicate rows against the stored Pubby interaction so nothing counts
  or renders twice.
- `users`: the profile posts timeline
  (`GET /api/v1/users/{username}/activities?mode=posts`) now folds the
  user's boosts in by default and offers Mastodon-style
  `include_boosts` (default `true`) and `include_replies` (default
  `false`) filters, mirrored as checkboxes on the profile Posts tab.
- `statuses`: Standalone status posts. `POST /api/v1/statuses/` creates a
  `create` activity on the author's `user` entity that federates as a
  `Create(Note)` when federation is enabled and the visibility federates
  (`public`, `followers`, `mentioned`), and stays local otherwise
  (`local`, `private`, or federation disabled). Statuses support
  `text/markdown` (default) and `text/plain` source (`content_type`), an
  optional BCP-47 `language` mirrored into the object's `contentMap`,
  `@handle` mentions, `#hashtags`, up to four uploaded file attachments
  (`media_ids`, backed by the existing static storage) and up to four
  hosted-track attachments (`track_ids`, serialized as `Audio`
  attachments). `ActivityResponse` now reports `language` and the object's
  `attachments`. `PATCH /api/v1/activities/{id}` additionally accepts
  `content_type`, `language`, `media_ids` and `track_ids`, rebuilding the
  object's user-managed attachments (marked `songhive:fileId`/
  `songhive:trackId` in the AP document) while preserving entity-owned
  ones. Users can pick their default post format via the new
  `status_content_type` profile field (`PATCH /api/v1/users/me`).
- `tracks`: `POST /api/v1/tracks/{id}/publish` accepts `content_type`,
  `language`, and `media_ids` so track publications share the same
  composition options as standalone statuses.
- `frontend`: A shared `StatusComposer` component drives both surfaces —
  a Compose button on the own profile page (`/@{user}`) and the share
  dialog's Fediverse tab for tracks. It offers a format picker defaulting
  to the user's preference, a visibility picker, a language field
  defaulting to the browser locale, `@` mention autocomplete over local
  users, a track-only attach search based on `SearchBar`, and file
  attachments. `ActivityCard` renders activity attachments (images
  inline, audio in a player, other files as links), and the activity edit
  modal is the same composer pre-filled with the existing post.
- `shares`: `GET /api/v1/shares/mine` lists the share grants and share
  URL tokens created by the current user, and creators can revoke their
  own grants and tokens; the SPA exposes the list at `/shares`.
- `swagger-ui`: Replace the separate swagger-ui container (only available in
  the docker-compose setup) with a bundled Swagger UI built in the frontend.
- `replies`: Reply threads now render Mastodon-style — the flat reply
  listing is grouped into one thread per root reply with a single
  vertical line. `reply_count` is transitive over the whole
  `in_reply_to` subtree (remote-to-remote chains are followed through
  object ids), the replies endpoint returns all thread descendants, and
  remote replies expose `in_reply_to` so clients can regroup them.
  ([`5d24b81`](https://git.platypush.tech/blacklight/songhive/commit/5d24b817d006df616cd9b2f5ad116d5d15f12a5b))
- `federation`: Profile pages now advertise the Mastodon-style actor URL
  (`https://<instance>/@{username}`) in their `rel="me"` links.
  ([`c1569ff`](https://git.platypush.tech/blacklight/songhive/commit/c1569ff9040c71b2c79a4a5d90cfe8f92f95514c))
- `frontend`: Artist and album names in track search results now link to
  their respective pages.
  ([`880cd81`](https://git.platypush.tech/blacklight/songhive/commit/880cd818449c595311b8cfce426e2d5ce7294010))
- `frontend`: The status composer can now be submitted with
  Ctrl/Cmd+Enter.
  ([`c0acca1`](https://git.platypush.tech/blacklight/songhive/commit/c0acca1ed00eb9b0bac6609ab608e15a993991b5))
- `tags`: Activity hashtags are now indexed — activity-only tags appear
  in tag lists, and tag item pages return the matching posts as an
  `activity` item type, filtered by the same visibility rules as other
  content.
  ([`9cc3e95`](https://git.platypush.tech/blacklight/songhive/commit/9cc3e959275b14aea11f52cb5ac343511dd214fb))
- `activities`: Activities now have permalink pages at
  `/activities/{id}` showing the post with its ancestor chain and
  expanded replies. `ActivityCard` navigates to the permalink (copy-link
  remains for anonymous/read-only contexts), `GET
  /api/v1/activities/lookup` resolves object URLs to stored activities,
  and browser hits on `/users/{name}/objects/{id}` redirect to the
  permalink page.
  ([`5219aba`](https://git.platypush.tech/blacklight/songhive/commit/5219aba13cce932357ccf8bd10264d244b732875))
- `activities`: Permalinks serve the ActivityPub object under content
  negotiation (with `rel=alternate` hints and redirects for browser
  hits), and the reply composer prefills the author's handle plus the
  thread's existing mentions, deduplicated and skipping the replier.
  ([`d55ba4a`](https://git.platypush.tech/blacklight/songhive/commit/d55ba4a5b7a9070cd7e56e82b1883d0a4ac86b5d))
- `player`: Clicking an item in the play queue now jumps to it and
  starts playback.
  ([`bb99933`](https://git.platypush.tech/blacklight/songhive/commit/bb999339a35419835fc9cda4905f17aa1acfec22))
- `tracks`: Library and playlist track lists can be filtered with a `q`
  search query matching title, artist, album, tag or genre — both views
  gained a search bar, and playlist reordering is disabled while a
  search is active.
  ([`f05e532`](https://git.platypush.tech/blacklight/songhive/commit/f05e5322d8e5d77c1cea3f22c941b7821e9248d0))
- `frontend`: Activity card actions (copy link, edit, delete) and
  per-notification actions (mark read/unread, dismiss) moved into `...`
  overflow menus.
  ([`54abc8e`](https://git.platypush.tech/blacklight/songhive/commit/54abc8e3ced934fb1fe2334989de2aa00ba0b83b))

## 0.1.2

### Added

- `frontend`: Support for switching theme and accent colors from the
  `/settings` page.
  ([`c2f4d2f`](https://git.platypush.tech/blacklight/songhive/commit/c2f4d2fe4a47bf658b66be7ffba24e313a651c18),
   [`9554846`](https://git.platypush.tech/blacklight/songhive/commit/9554846655fb5de873502ae6501680bf3df2b79b))
- `federation`: Local users' followers are now stored and surfaced.
  Incoming `Follow` activities persist the remote actor (with its fetched
  actor document) in pubby's `federation_followers` storage, and
  `Undo(Follow)` or a `Delete` of the follower's actor removes the row.
  `GET /api/v1/users/{username}` and the user listing report
  `followers_count`, and a new paginated
  `GET /api/v1/users/{username}/followers` endpoint returns follower
  details (`actor_url`, `display_name`, `avatar_url`, `followed_at`)
  sorted newest-first.
  ([`478086b`](https://git.platypush.tech/blacklight/songhive/commit/478086bb25ab23beeff8ac6c0d4cf92f1c088496))
- `frontend`: The user profile page (`/@{user}`) shows the follower count
  as a link to the new `/@{user}/followers` page, which lists follower
  details ordered by follow time.
  ([`478086b`](https://git.platypush.tech/blacklight/songhive/commit/478086bb25ab23beeff8ac6c0d4cf92f1c088496))

### Fixed

- `frontend`: Editing an activity now refreshes its `ActivityCard`
  immediately everywhere it appears. `store.update` previously only
  patched `store.items`, which powers `ActivityFeed`; cards rendered from
  the profile posts/activity tabs, tag detail activity lists, and
  notifications kept showing the stale copy until reload. The activities
  store now keeps a per-id cache of the latest PATCH result
  (`updatedActivity`) plus a `removedIds` set (`isRemoved`), and
  `ActivityCard` renders the cached copy when present and hides itself
  after deletion.
  ([`911ddc7`](https://git.platypush.tech/blacklight/songhive/commit/911ddc73740988f2176ddf11acb6f879091294e4))
- `profile`: The profile page now displays and copies the fully
  qualified handle (`@user@instance`, derived from the instance URI)
  instead of the bare `@username`.
  ([`44033aa`](https://git.platypush.tech/blacklight/songhive/commit/44033aa7f60d2286224dd7a0b1e36deea670c3b1))

## 0.1.1

### Added

- `auth`: Browser sessions are now authenticated with server-managed
  `HttpOnly` cookies instead of JavaScript-readable JWTs. Login and
  refresh set `access_token` and `refresh_token` `HttpOnly` cookies
  (the latter scoped to `Path=/api/v1/auth`) plus a readable
  `csrf_token` cookie; logout clears them. `api/cookies.py` centralizes
  cookie issuance with new `auth.cookie_secure` (Secure by default
  outside debug mode), `auth.cookie_samesite` (default `lax`), and
  `auth.cookie_domain` options. Refresh and logout accept the refresh
  token from either the JSON body (API clients) or the cookie
  (browsers), failed refreshes clear stale cookies, and
  `GET /api/v1/auth/sessions` marks the caller's current session by
  hashing the refresh cookie when `current_session_id` is omitted.
- `security`: New `CsrfMiddleware` (`api/middleware/csrf.py`) enforces a
  double-submit check: unsafe requests that carry an auth cookie and no
  `Authorization` header must echo the `csrf_token` cookie in
  `X-CSRF-Token`. Session-lifecycle endpoints (login, register, refresh,
  logout, password reset, OAuth token endpoints) are exempt; bearer
  clients and safe methods are unaffected.
- `api`: Read-only media endpoints (`GET /api/v1/files/{id}/download`,
  `GET /api/v1/tracks/{id}/download`, `GET /api/v1/stream/{id}`) now
  return `Access-Control-Allow-Origin: *` so remote Fediverse web
  clients (e.g. Akkoma/Mangane) can embed audio directly.
  `MediaCorsMiddleware` answers preflights (allowing `Range`) and
  exposes `Content-Range`/`Accept-Ranges`/`Content-Length`; `Vary:
  Origin` plus pass-through for configured `cors_origins` keeps the
  credentialed allowlist working, and the Tornado `StreamHandler` sets
  the same headers itself since it bypasses FastAPI middleware.
- `notifications`: User notifications for follows, likes, boosts, quotes,
  replies, mentions, and shares. `Notification` and
  `NotificationPreference` models back per-type delivery targets (in-app,
  individual email, daily email digest); `services/notifications.py`
  resolves preferences, deduplicates unseen rows, pushes targeted
  WebSocket events (`EventWebSocket.send_to_user`), and enqueues
  notification emails for verified addresses. Authenticated routes under
  `/api/v1/notifications/` provide the paginated list, unread count,
  seen/unseen management, and the preference matrix; scheduled Celery
  tasks send the daily digest and purge seen rows past
  `notifications.retention_days`. Admins can purge manually via
  `POST /api/v1/admin/notifications/purge` (audited), the
  `/admin/tasks` page, or `songhive admin purge-notifications`.
  The frontend gains a
  `/notifications` page with a live unread nav badge, toast alerts for
  incoming events, IntersectionObserver auto-seen, and a per-type
  delivery matrix under `/settings?tab=notifications`.
  Notifications are retracted when their event is undone: local
  unfavorites and share-grant revocations, activity/entity deletion, user
  deletion, and federated `Undo`/`Delete` activities all remove the
  related rows and push a `notification_deleted` WebSocket event to the
  recipient. Recipients can also dismiss notifications individually or in
  bulk, mark selections read/unread, and clear everything via
  `DELETE /notifications/{id}`, `POST /notifications/delete`, and
  `POST /notifications/clear`. The list can be narrowed by type with a
  multi-select pill filter (union semantics, empty = all types) backed by
  the `type` CSV allowlist on `GET /api/v1/notifications/`; incoming
  events of filtered-out types still bump the unread badge but stay off
  the list.
  Notification rows carry a denormalized payload — actor display
  name/avatar, note content snapshots, and resolved local item references —
  so `/notifications` renders rich context: a read-only activity card for
  mentions/replies/quotes, a user card for follows and remote likes/boosts,
  and a title-and-cover item card for shares and local likes/boosts.
  Editing an activity propagates to its notifications: local activity and
  track metadata edits, and incoming federated `Update` activities, refresh
  the stored content/actor/item fields and push a `notification_updated`
  WebSocket event; when an edit removes the notification's basis (an
  unmentioned recipient, a retargeted reply/quote) the row is retracted
  instead.

### Fixed

- `notifications`: Liking another local user's activity
  (`POST /api/v1/activities/{id}/like`) now creates a `like` notification
  for the activity's owner — the hook previously only notified remote
  authors through federation fan-out. The row records the like's own
  object id so retracting the like (unlike) removes it.
- `websockets`: WebSocket events emitted outside the web process (e.g.
  federated follow/like/boost/reply/mention notifications created by the
  Celery worker, or `import.*` broadcasts) now reach connected clients.
  `broadcast`/`send_to_user` publish an envelope to the Redis channel
  `songhive:ws-events`, and the Tornado process fans it out to local
  connections via `ws_event_subscriber`.
- `websockets`: Repeated unauthenticated handshakes (e.g. stale frontend
  builds retrying an expired token every second) are now throttled
  server-side: consecutive auth failures per `(remote IP, token)` delay
  the `4001` close exponentially, capped at 30s.

### Changed

- `frontend`: The SPA no longer stores JWTs in `localStorage` or in a
  JavaScript-readable cookie. `api/client.ts` sends `credentials:
  "same-origin"` on every request and echoes `X-CSRF-Token` on unsafe
  methods (re-reading the rotated cookie after a 401 refresh); the auth
  store persists only the non-sensitive user profile and bootstraps via
  `GET /api/v1/users/me`; stream URLs and the WebSocket handshake carry
  no token — `StreamHandler` and `EventWebSocket` accept the
  `access_token` cookie, with `?token=` still supported on the socket
  for API clients. Bearer authentication and the JSON token pair in
  login/refresh responses are unchanged for non-browser clients.
  Same-origin SPA/API hosting is assumed (production static serving and
  the Vite dev proxy both provide it); upgrading browsers drop the
  legacy localStorage tokens and sign in once to get the new cookies.

## 0.1.0

### Added

- `tags`: Add an "Activities" section to tag detail pages. A new
  `activity_tags` association table links `Activity` and `Tag` rows.
  Activities that contain hashtags are parsed on local creation,
  update, federated track publication, and track metadata resync.
  `GET /api/v1/tags/{tag}/activities` returns a cursor-paginated
  `ActivityListResponse` filtered by activity visibility and containing
  entity access. The frontend `TagDetailView` gains an optional
  `activityLoader` prop and renders matched `ActivityCard`s in a new
  "Activities" tab with a "Load more" button.
- `frontend`: Add activity feeds for entities. A shared
  `EntityActivitiesView` (lazy routes `/{track|album|artist|playlist|library}/{id}/activities`,
  linked from each entity detail page's actions and from the track
  list's per-row context menu) renders
  `components/activities/ActivityFeed.vue` — filter tabs mapping to the
  endpoint's `activity_type`/`source_type` params, keyset `cursor`
  "load more" pagination, and per-activity `ActivityCard`s with a like
  action (`POST /api/v1/activities/{id}/like`) and an owner/admin edit
  modal (`PATCH /api/v1/activities/{id}`). Backed by
  `stores/activities.ts` and `api/activities.ts`; remote activity content
  is stripped to plain text rather than trusting remote-supplied HTML.
- `federation`: Extend `GET /users/{username}/objects/{object_id}` to
  dereference activities in addition to tracks. Activities resolve by
  `local_object_id`/`source_id` under their owner's namespace;
  soft-deleted activities are served as `Tombstone` objects (the shared
  `federation/activities.build_tombstone_object` shape, mirroring the
  object embedded in `Delete` deliveries), live
  payload-bearing activities return their stored AP document — `Create`
  envelopes are unwrapped so the embedded object is served, since the
  activity's `source_id` identifies the object — and
  payload-less content activities are served as a `Note` synthesized by
  `federation/activities.build_activity_object`. Only federating
  visibilities (`mentioned`/`followers`/`public`) are served. Since
  object URLs double as the objects' own `url`, clients not accepting an
  ActivityStreams media type are redirected to the SPA: a track-resolved
  object goes to the track page, an activity-resolved object to the
  entity's activity feed.
- `federation`: `GET /tracks/{track_id}` now redirects ActivityPub fetches
  (303 See Other) to the track's earliest surviving local share when no
  published `Audio` object exists, so a remote URL search (e.g. pasting a
  track link into Mastodon) resolves to the first `Note` post instead of
  answering 404.
- `federation`: Add activity interactions — `POST
  /api/v1/activities/{id}/like` records an idempotent `like` activity that
  inherits the target's visibility, stores an ActivityPub `Like` payload
  (`federation/activities.create_like_activity`), and fans out through
  `services/activities.fan_out_like_activity`.
  `services/activities.can_view_activity` centralizes who may see an
  activity (entity ACL + per-activity visibility).
- `federation`: Add visibility-driven fan-out with per-inbox bookkeeping
  (`services/activities.resolve_audience` and `fan_out_activity`).
  `public`/`followers` activities reach the author's follower inboxes
  (`services/federation.get_follower_inboxes`, backed by
  `pubby.collect_inboxes`) plus remote mentioned actors
  (`services/federation.resolve_actor_inbox` reads the
  `federation_actor_cache` before a signed actor-document fetch);
  `mentioned` activities reach mentioned actors only, and
  `private`/`local` never federate. Each resolved inbox is recorded as an
  `ActivityTarget` row (`sent`/`failed`/`skipped`, with `attempts`,
  `last_error`, and `last_attempt_at`) and delivered via
  `tasks.federation.deliver_activity`; likes on remote activities also
  reach the liked author's inbox.
- `federation`: Add `PATCH /api/v1/activities/{id}` for activity edits.
  Content changes re-run the mention pipeline in
  `services/activities.update_activity` — `@handle`s are re-resolved, the
  rendered `content` and `activity_mentions` rows are replaced, and an
  embedded payload object's `content`/`tag` are rebuilt via
  `pubby.set_object_content` plus the pipeline's `Mention` tags — and fan
  an `Update` carrying the rebuilt object (stamped with `updated`) out to
  the inboxes recorded as `sent` via
  `services/activities.fan_out_activity_update`; inboxes first reached by
  the edit (e.g. newly mentioned actors) receive the stored `Create`
  instead. Visibility changes flow through
  `VisibilityRules.cascade_visibility_update` so inboxes that already
  received the activity get an `Update` or a `Delete(Tombstone)`.
- `federation`: Add a mention pipeline (`services/mentions.py`) that
  extracts `@user`/`@user@domain` handles from activity content, resolves
  local handles against the users table and remote handles via WebFinger
  (`pubby.resolve_actor_url`) with instance allow/block gating, and renders
  safe HTML plus ActivityPub `Mention`/`Hashtag` tags
  (`pubby.render_link_anchor`, `pubby.render_post_html`).
- `federation`: Add the public activity read endpoint `GET
  /api/v1/{entity_type}/{entity_id}/activities` backed by
  `services/activities.list_activities`. Anonymous requesters may read
  `public` activities on publicly accessible entities; authenticated users
  additionally see `local`/`followers` activities, their own activities, and
  `mentioned` activities that name them, with per-activity visibility
  enforced in SQL so keyset pagination on `(published_at, id)` stays
  correct. Supports `activity_type`/`source_type` filters, an opaque
  base64url `cursor`, and `limit` (1–100, default 20).
- `federation`: Add `DELETE /api/v1/activities/{id}` for activity
  retraction. Behind the same `acl.can_manage` gate as `PATCH`, it calls
  `services/activities.retract_activity`: local activities are soft-deleted
  and a `Delete(Tombstone)` is fanned out to every inbox recorded as `sent`
  in `activity_targets`, while remote activities are simply removed
  locally.
- `frontend`: Activity cards gain an owner/admin delete action (confirm
  dialog → `DELETE /api/v1/activities/{id}`) so federated shares can be
  retracted from the feed.
- `federation`: Add post visibility and object-type selection to track
  publication. `POST /api/v1/tracks/{id}/publish` accepts an optional
  `visibility` (default `public`) which is stored on the recorded `create`
  activity and drives the `to`/`cc` addressing of both the `Create`
  envelope and the embedded object via `activity_audience`;
  `public`/`followers`
  reach follower inboxes plus remote mentioned actors, `mentioned` reaches
  only the mentioned actors, and `private`/`local` record the share without
  federating it. An optional `object_type` (default `note`) selects the
  federated object shape: `note` shares the track as a `Create(Note)` —
  the post body renders on remote servers that drop `content` on `Audio`
  objects (e.g. Mastodon) — with the stream embedded as an `Audio`-typed
  attachment linked to the track's canonical object; `audio` republishes
  the canonical `Create(Audio)` media object, minting a fresh
  `federation_object_id` per publication. A `Note` share's `url` is its
  own object id rather than the track page: the track URL is the
  canonical `Audio` object's identity (it dereferences to the `Audio`
  document, which is why a remote URL search returns only that object),
  and giving the share its own `url` keeps the two objects' identities
  distinct. The track page still ends the share's `content` as the
  appended link `normalize_post_content` emits — the page is now passed
  explicitly (`link_href`) since the object's `url` no longer carries it. The one-off `status` now also
  runs through the
  `process_mentions` pipeline — `@handle`s are resolved into
  `activity_mentions` rows, `Mention` tags, and mention-aware `content` —
  so `mentioned` publications have a deliverable audience. The Share →
  Fediverse tab gains a visibility picker and a `Note`/`Audio` selector
  with guidance text, and visibility edits now rewrite
  the stored payload's `to`/`cc` (`cascade_visibility_update`) so
  re-deliveries carry the current audience; `sync_track_publications`
  re-applies the stored audience and `Mention` tags when rebuilding the
  object after a metadata edit.
- `federation`: Make upload-time federation publication opt-in. The
  `/api/v1/files/upload` endpoints and `/{library_id}/tracks` uploads take
  a `publish` flag (default `false`); without it, uploaded tracks stay
  local with no `federation_object_id` and no publication activity. The
  flag is carried through bulk uploads, the synchronous library import
  path, the `process_upload` Celery task (which defaults it to `true` so
  directory scans keep publishing), and the external-duplicate resolution
  token so the choice survives the pending-upload round-trip. The instance
  endpoint exposes `federation_enabled`, and the upload forms show a
  "Publish on the Fediverse" checkbox only when the instance federates and
  the upload visibility is `public`.
- `ui`: Entity detail pages (library, playlist, album, track) now render
  the owner with the `UserLink` component, linking local users to
  `/@{username}` and remote users to their `actor_url`. `useEntityMeta`
  returns the full `UserSummary` owner object, and backend detail responses
  expose `owner_id` for any ACL-authorized viewer and include a nested
  `owner` summary via `?include=owner`.
- `pwa`: Add PWA support. ([`a662a0c`](https://git.platypush.tech/blacklight/songhive/commit/a662a0c013513419489910eb9f8b5bfe1d4e6f23))
- Add systemd units and installer; extend config lookup. ([`832c3b8`](https://git.platypush.tech/blacklight/songhive/commit/832c3b8a39549915565657affd7975afc9b56a43))
- `history`: Add card layout for narrow viewports. ([`8026188`](https://git.platypush.tech/blacklight/songhive/commit/80261888de01c0089a91622115d4ab66b1ac4b77))
- `frontend`: Add bulk track metadata editor. ([`d9c6423`](https://git.platypush.tech/blacklight/songhive/commit/d9c6423993a03c88f403b67e9c9a3d5b4b0a00af))
- `federation`: Fan out actor profile updates to followers. ([`3faf70b`](https://git.platypush.tech/blacklight/songhive/commit/3faf70bf1c1defcd618961ed104f5d3301c779aa))
- `tracks`: Add descriptions and manual ActivityPub publish. ([`dd07a69`](https://git.platypush.tech/blacklight/songhive/commit/dd07a69079b04f7e62dc56f101a496ebb559571b))
- Add federation activity models and migration. ([`f4a1dd7`](https://git.platypush.tech/blacklight/songhive/commit/f4a1dd70c76f28d55f8c2f6090dee78267f9f9bf))
- Add activity service and cascade retraction on entity delete. ([`b934356`](https://git.platypush.tech/blacklight/songhive/commit/b934356391b176d913a5f969e6a3b54a7c26fa60))
- `api`: Include source actor avatar URL in activity list responses. ([`0b31ace`](https://git.platypush.tech/blacklight/songhive/commit/0b31ace444dad9c61ef899d34296d56290581b9d))
- `activities`: Add actor display name and visibility-aware audience. ([`675fe27`](https://git.platypush.tech/blacklight/songhive/commit/675fe27a190219f68cc15c11aac49bcfbf36c672))
- `activity-card`: Add copy URL action button. ([`f8032c9`](https://git.platypush.tech/blacklight/songhive/commit/f8032c92c8780ce90f32af35f3f3bb84bbb4946e))
- Add user profiles, user directory, and tag activity feeds. ([`a54df6a`](https://git.platypush.tech/blacklight/songhive/commit/a54df6a336b4d980cacd931b953e8acd6084b902))
- `search`: Implemented general-purpose search. ([`e5028b6`](https://git.platypush.tech/blacklight/songhive/commit/e5028b685ff60951188ad462a7df739c00131690))
- `frontend`: Replace static input text for user shares with SearchBar. ([`bbed416`](https://git.platypush.tech/blacklight/songhive/commit/bbed4160c4970abf4d8a08f36d9207d3418f510c))
- Add bulk add-to-library/playlist for selected tracks. ([`b580f28`](https://git.platypush.tech/blacklight/songhive/commit/b580f2856dd8034b10a981d5052516e5a81797a8))
- `frontend`: Added links to author and post on ActivityCard. ([`95d0fd4`](https://git.platypush.tech/blacklight/songhive/commit/95d0fd47901cbe746765af4208bb2abf368f4d3e))

### Changed

- `federation`: Track publications are now recorded as local `create`
  activities. Every publish path — `POST /api/v1/tracks/{id}/publish`,
  uploads and imports of public tracks that opt in with `publish=true`,
  bulk library uploads, Celery `process_upload`, and entity visibility
  transitions to `public` — calls
  `services/activities.record_track_publication`, which stores the
  `Create` payload on an `Activity` row (entity- and
  `local_object_id`-linked to the track, `source_id` matching the
  published object URL) and fans it out through `fan_out_activity` so each
  delivered inbox is tracked in `activity_targets`. Publications therefore
  appear in the entity's activity feed and can be retracted per-activity.
  The superseded `services/federation.publish_track_activity` is removed;
  `unpublish_track_activity` still drives track-level `Delete(Tombstone)`
  on visibility loss and entity deletion, and
  `services/activities.retract_track_publications` retracts every live
  publication row — the canonical `Audio` and any `Note` shares — through
  `retract_activity`, delivering a per-publication `Delete(Tombstone)` for
  each `source_id` when a track leaves the fediverse. Metadata edits on a
  published track — `PATCH /api/v1/tracks/{id}` touching `title`,
  `artist_name`, `description`, or `genre` — re-sync the stored object via
  `services/activities.sync_track_publications`, dispatching on the stored
  object `type` (`Audio` or `Note`), and fan an `Update`
  carrying the rebuilt object out to delivered inboxes; a one-off
  `status` used at publication time is preserved as the post body.
- `federation`: Delegate federation primitives to pubby 0.3.2 — domain
  normalization and allow/block matching (`pubby.moderation`), async→sync
  database URL conversion (`pubby.storage.adapters.db.to_sync_url`), actor
  key provisioning (`pubby.crypto.ensure_private_key_file`), content and
  duration rendering (`pubby.content.set_object_content`,
  `pubby.content.format_duration`), follower inbox collection
  (`pubby.collect_inboxes`), one-shot signed delivery
  (`pubby.deliver_activity`), `Like` and `Delete(Tombstone)` payload
  building (`pubby.build_like_activity`, `pubby.build_delete_activity`),
  and remote actor inbox resolution (`pubby.resolve_actor_inbox`).
  Songhive keeps Celery orchestration, the retry policy, per-user actor
  documents, `federation_*` table naming, and the
  `Visibility`-to-audience adapter in `federation.activities`.
- `federation`: The instance-level `/ap` inbox and pubby's outbound fan-out
  now enforce the configured `allowed_instances`/`blocked_instances` lists.
- `federation`: The federated `Audio` object's `name` is now an anchor —
  `<a href="{track_url}">{artist} - {title}</a>` — so Mastodon-family
  servers render the post header as a link to the track page instead of
  the bare title. (Mastodon interpolates `name` unescaped into the
  converted-object `<h2>`; the appended track-URL line it adds on its own
  is not under our control, and is rendered as plain text there because
  Mastodon's link extractor does not recognize the `.music` gTLD.)
- `federation`: Federated `Audio` durations are now emitted as proper
  ISO-8601 strings with hour support (e.g. `PT1H2M3S` for tracks ≥ 1 hour,
  `PT2M` instead of `PT2M0S`).
- `federation`: Outbound deliveries now send a `User-Agent: pubby/<version>`
  header and also sign `Content-Length`; `Accept` is no longer sent.
- `requirements`: Security upgrade for cryptography. ([`e0b3b91`](https://git.platypush.tech/blacklight/songhive/commit/e0b3b917dd233532025d867e0fc92d355b5e6d9f))
- Better dark theme colors and link color consistency. ([`a9ab660`](https://git.platypush.tech/blacklight/songhive/commit/a9ab660c29caa3e13e7299580c225af88f0947a6))
- `activities`: Better responsive design for Activity cards. ([`e1986d0`](https://git.platypush.tech/blacklight/songhive/commit/e1986d0c24d490cf688e7da70ab5fcee0519a6b2))
- `favicon`: More compact favicon, better transparency. ([`986b804`](https://git.platypush.tech/blacklight/songhive/commit/986b804f4367b2b41ac25dec7947f92710013de6))
- `nav`: Keep footer at bottom, apply overflow only to nav content. ([`921bd3d`](https://git.platypush.tech/blacklight/songhive/commit/921bd3d292bfc44c6a39343304bc2c67d1093d4e))

### Fixed

- `federation`: Published `Audio` objects now render their post text on
  Mastodon-family servers: they treat `Audio` as a "converted" object type
  and display `name`/`summary`/`url` instead of `content`, so the rendered
  description (or the one-off `status` from `POST
  /api/v1/tracks/{id}/publish`) is now mirrored into `summary`. The `url`
  links also carry `mimeType` alongside `mediaType` so remote link
  selection picks the `text/html` track page rather than the raw audio
  download URL.
- `federation`: Tracks shared via Share → Fediverse (and any other publish
  path) now appear under `/{entity}/{id}/activities` and in the
  `activities` table. Publication previously only delivered a
  `Create(Audio)` to follower inboxes without recording an `Activity` row,
  so the share was invisible in the feed and could not be retracted.
- `federation`: Line breaks in federated post text are now preserved on
  remote servers. `pubby.render_post_html`/`pubby.render_bio_html` convert
  newlines to `<br>` elements — ActivityPub `content`/`summary` are HTML
  fields, and Mastodon-family renderers collapsed literal newlines into
  spaces. This applies to activity `content`, the `Audio` object's
  `content`/`summary`, and actor bios.
- `federation`: Published track URLs are now resolvable from remote
  servers, so pasting `https://{domain}/tracks/{id}` into e.g. Mastodon's
  search box imports the post. `GET /tracks/{track_id}` content-negotiates:
  clients accepting `application/activity+json`/`application/ld+json`
  receive the track's `Audio` object, while browsers get the SPA shell
  annotated with a `Link: rel="alternate"` header and a
  `<link rel="alternate">` element pointing at the object URL. The object
  is only served while the track is published (`federation_object_id`
  set). Served track objects — at both the track page and
  `/users/{username}/objects/{id}` — now carry a top-level `@context`
  (context-less documents were rejected upstream) and the `public`
  `to`/`cc` audience (audience-less objects imported as direct-only),
  and `attributedTo` leads with the publishing actor instead of the
  non-dereferenceable artist page URL so remote importers resolve the
  author. `docker/nginx.conf` proxies AP `Accept` requests for
  `/tracks/<id>` to the backend while browsers keep getting the SPA.
- `layout`: Respect safe-area insets and raise sidebar z-index. ([`dfb6d21`](https://git.platypush.tech/blacklight/songhive/commit/dfb6d2159f58ba56bce5fd996fe475a1c48a74f1))
- `albums`: Propagate visibility changes to tracks. ([`3c64123`](https://git.platypush.tech/blacklight/songhive/commit/3c641237b6f7847603b0884e532e37255909e307))
- `profile`: Always send updated links on profile save. ([`a89f830`](https://git.platypush.tech/blacklight/songhive/commit/a89f8304d375d8418c52d62bccac8dd229dab399))
- `federation`: Sanitize and linkify actor profile links. ([`9b1e53f`](https://git.platypush.tech/blacklight/songhive/commit/9b1e53f7827e2cecc28475ab743207cb539f3e7c))
- `federation`: Linkify bio URLs and simplify profile link text. ([`acf6be2`](https://git.platypush.tech/blacklight/songhive/commit/acf6be2bd37a5000a26995ac865d5d7ece4818c3))
- `activities`: Return updated activity and audit mutations. ([`de708c2`](https://git.platypush.tech/blacklight/songhive/commit/de708c23b1a9b3ca2730065bf240026b7d039dd1))
- `share`: Map user shares both to user_id and username. ([`1c8343a`](https://git.platypush.tech/blacklight/songhive/commit/1c8343ab759844f5598a45c791fe8d22d42e375b))
- `search`: Increase autocompleteDelay: 300->750 ms. ([`2b199bc`](https://git.platypush.tech/blacklight/songhive/commit/2b199bcf1eeb35380c62950eacf8a3a308b3e1d4))
- `frontend`: Include artist and album info on /@{user}/tracks. ([`5bc55a5`](https://git.platypush.tech/blacklight/songhive/commit/5bc55a5a967d5e7b520cd563e8a2744fc4e22cc4))
- `frontend`: Pagination for /@{user}/(tracks|albums|playlists|libraries). ([`7af69ea`](https://git.platypush.tech/blacklight/songhive/commit/7af69eaf689d52ed6ccca1bb1095fec2ecad463f))
- `share`: Tracks in an album should be shared when the album is shared. ([`380c970`](https://git.platypush.tech/blacklight/songhive/commit/380c970349da666c33c9257fea65fa9c6babf329))
- `share`: Tracks in a playlist should be shared when the playlist is shared. ([`74a505b`](https://git.platypush.tech/blacklight/songhive/commit/74a505beff24eea49e6c04d61558e100df205587))
- `share`: Tracks in a library should be shared when the library is shared. ([`95a3e60`](https://git.platypush.tech/blacklight/songhive/commit/95a3e601122008a16befc1dac365ac1866c02c9d))

## 0.0.15

### Added

- Add external library support with syncing, streaming, upload duplicate
  handling, and a management UI. ([`a4746e3`](https://git.platypush.tech/blacklight/songhive/commit/a4746e35b907a81eb8cc9986be25b716bb7f7532))
- `external-libraries`: Add a local filesystem adapter with filesystem-change
  watchdog, provider templates, and optional source-file deletion for external
  libraries. ([`efda28f`](https://git.platypush.tech/blacklight/songhive/commit/efda28fe61132f2e2ca789d0089410c126faa302))
- Add separate loading states for pagination in track lists. ([`1ad5f3f`](https://git.platypush.tech/blacklight/songhive/commit/1ad5f3f1f258abcac86d209d46620f5eade485c6))
- `files`: Add a cancel upload button for single and bulk in-progress uploads. ([`12dee39`](https://git.platypush.tech/blacklight/songhive/commit/12dee39a59334db1c22b0bcb4d9982636a24ba57))
- `tracks`: Support renaming a track's source filename in the API and UI, and
  harden download filename sanitization. ([`95ae8ca`](https://git.platypush.tech/blacklight/songhive/commit/95ae8ca995b5d8c5a5b520028deccbf7c8e7fa7f))
- Handle duplicate playlist track additions by returning a conflict, allowing an
  override, and adding a confirmation UI. ([`55e46e6`](https://git.platypush.tech/blacklight/songhive/commit/55e46e6b1a586e95f8ce6aaef8ec099d1526ad31))

### Fixed

- `external-libraries`: Correct sync runs, PATCH null handling, and UI polling. ([`695771b`](https://git.platypush.tech/blacklight/songhive/commit/695771b5e3545c8f61a9a87e40acf1d21c3cdd06))
- `music`: Filter tracks and albums by normalised genre associations, ensuring
  all tagged tracks appear in genre listings and API results. ([`57fbaa2`](https://git.platypush.tech/blacklight/songhive/commit/57fbaa29d0f2ca2b9b119045cd5aa2295b7f984f))

## 0.0.14

### Added

- Add playlist track reorder endpoint ([`b73c52c`](https://git.platypush.tech/blacklight/songhive/commit/b73c52ccb1c4948bcddeb1ffb8ad3b9f4e53b3a2))
- `frontend`: Add playlist track reordering UI and API support ([`dbfc31f`](https://git.platypush.tech/blacklight/songhive/commit/dbfc31fdcb391e00ff6ec11f9a2df0a53eee16e8))
- `files`: Add bulk file upload endpoint with size and count limits ([`393db57`](https://git.platypush.tech/blacklight/songhive/commit/393db57d47e702a76ccb350522196735cb29b189))
- `files`: Wire up bulk upload endpoint in the frontend ([`5ebb1ec`](https://git.platypush.tech/blacklight/songhive/commit/5ebb1ec3c6722325e568566abd224f2979158fcd))

### Changed

- `acl`: Batch track access checks with select-in queries ([`c48cea0`](https://git.platypush.tech/blacklight/songhive/commit/c48cea0b54283765d633afbc4ef66579f27b1a24))
- Update config example and architecture config keys ([`0852e58`](https://git.platypush.tech/blacklight/songhive/commit/0852e58d063859b5f901d1795e8784da04aeeb3e))

### Fixed

- `files`: Report upload progress when total is missing ([`a1f0452`](https://git.platypush.tech/blacklight/songhive/commit/a1f04526ff8787f2ecfde8ab59404f0d490c658f))
- `redis`: Use dedicated client for Tornado loop ([`653cdcc`](https://git.platypush.tech/blacklight/songhive/commit/653cdcc1a6fa21d38493d8f43a82684b1971fa77))

## 0.0.13

### Added

- `auth`: Add refresh-token session listing and revocation. ([`b519b11`](https://git.platypush.tech/blacklight/songhive/commit/b519b11a04009721d6fc2ec3d59608af1aebd80f))
- `auth`: Denylist access JWTs on session revocation. ([`f6f8e18`](https://git.platypush.tech/blacklight/songhive/commit/f6f8e184040e012cb619082fce7466c0905ca5dc))

### Fixed

- `stats`: Cast db aggregates to int for Redis cache. ([`8905919`](https://git.platypush.tech/blacklight/songhive/commit/890591928f73d0177519da67956282c69bd0c369))
- `docker`: Preserve client port in proxy Host header. ([`1d88ee0`](https://git.platypush.tech/blacklight/songhive/commit/1d88ee08c0eb51b22611265ff8515a3576219ae7))
- `storage`: Include all stored file references in orphaned cleanup. ([`24425ea`](https://git.platypush.tech/blacklight/songhive/commit/24425eaf7196346d5b63d42445f8c6671195f9ad))

## 0.0.12

### Added

- `i18n`: Add preview label to en locale. ([`f408805`](https://git.platypush.tech/blacklight/songhive/commit/f4088054d095102da4da4177ed80177f6c0a8db9))

### Changed

- `files-view`: Improved progress bar color contrast. ([`2777fd5`](https://git.platypush.tech/blacklight/songhive/commit/2777fd548d590f22d08d97d4c694e8348ac9a061))

### Fixed

- `db`: Use `NullPool` for the async engine by default so Tornado and a2wsgi
  request loops each create fresh asyncpg connections, preventing
  ``Future attached to a different loop`` errors
  during audio streaming. ([`1130aa8`](https://git.platypush.tech/blacklight/songhive/commit/1130aa8619b2e53e00909e887a9ee3f25f364979))

## 0.0.11

### Changed

- Clarify the example configuration's auth secret and SQLite database option. ([`53ff5be`](https://git.platypush.tech/blacklight/songhive/commit/53ff5bee36e0034ebaedcdff50353e7c7df51826))

### Fixed

- `migrations`: Serialize concurrent `ensure_migrated` runs to prevent
  duplicate-key crashes on fresh Docker Compose deployments. ([`877e1f6`](https://git.platypush.tech/blacklight/songhive/commit/877e1f6d5ccde51fd0d57c256064860d255dc811))
- `db`: Reset the async engine and session factory after Celery task event loops
  to prevent asyncpg loop-binding errors during track uploads and other
  background tasks. ([`ab53219`](https://git.platypush.tech/blacklight/songhive/commit/ab53219f93c4b80b721c4135a2cf0127bc1ec2cb))

## 0.0.10

### Changed

- `docker`: Switch Docker Compose to the published `quay.io/blacklight/songhive`
  image and add a `docker/bootstrap.sh` script to fetch compose files and sample
  config. ([`3cd029d`](https://git.platypush.tech/blacklight/songhive/commit/3cd029d3b71f8d52a7720d3f5b5ba8998779ccfd))
- Restructure the README install and run instructions, adding Docker bootstrap,
  local build, expanded pip setup, Celery and admin user steps, and updated
  nginx reverse proxy notes. ([`b397aa5`](https://git.platypush.tech/blacklight/songhive/commit/b397aa553645c8a8bda05dd0e6775ec4df417b27))
- `docker`: Speed up multi-arch image builds with `npm ci` and
  `package-lock.json`, split Python dependency layers, and `buildx` registry
  caching. ([`23d3e05`](https://git.platypush.tech/blacklight/songhive/commit/23d3e053c83feb284636439211f595f36be6ce07))
- `docker`: Replace `apt-get install ffmpeg` with the static
  `mwader/static-ffmpeg` binary to remove the large Debian dependency tree and
  reduce image size. ([`25b7030`](https://git.platypush.tech/blacklight/songhive/commit/25b7030961d2670dadd97ff45bfad82f9556eb66))
- Document SQLite as a database option, with a note that it is not recommended
  for large installations. ([`48ea6b1`](https://git.platypush.tech/blacklight/songhive/commit/48ea6b17aa29e70769738f482a436b28ea795acf))
- `drone`: Drop the multi-architecture `buildx` platform flag to avoid slow
  ARM64 QEMU emulation. ([`6e2790b`](https://git.platypush.tech/blacklight/songhive/commit/6e2790b2cc1f5f47aaf237676b4b01e7fb3aa8de))

### Fixed

- Correct the `config.toml.example` download URL in the Docker bootstrap script. ([`9649cf3`](https://git.platypush.tech/blacklight/songhive/commit/9649cf3007601fd541982b407ea59864ff3a27a2))
- `db`: Dispose the engine after the temporary settings overlay so request loops
  create fresh asyncpg connections on their own event loop. ([`5caf601`](https://git.platypush.tech/blacklight/songhive/commit/5caf60162d90f202532f8c9a3995e7e2a6646046))
- `bootstrap`: Skip downloading `config.toml.example` when `config.toml` already
  exists. ([`6a1c81c`](https://git.platypush.tech/blacklight/songhive/commit/6a1c81ce8767bf38748be587bdcf4db0699f7882))

## 0.0.9

### Fixes

- ci: Updated Python version for Docker image to 3.14.
- ci: Removed armv7 Docker image build process (psycopg2-binary is not supported on armv7).

## 0.0.8

### Fixes

- ci: Fixed Docker image release process.

## 0.0.2

Initial release.
