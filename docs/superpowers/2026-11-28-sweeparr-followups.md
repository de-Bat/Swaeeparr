# Sweeparr v1 — known follow-ups

Deferred minor findings from per-task reviews (final review triaged these as safe to wait; must-fix ones were fixed in the final fix wave).

- Task 4: minor (deferred): sync SQLAlchemy session inside async methods (blocks loop briefly)
- Task 4: minor (deferred): offers fixtures contain externalIds not requested by OFFERS_QUERY (drift)
- Task 4: minor (deferred): broad bare aliases "yes","hot","disney","max"
- Task 4: minor (deferred): Throttle accepts rate<=0 (ZeroDivision)
- Task 5: minor (deferred): no test for multi-version episode size sum / missing Size → 0 assertion
- Task 5: minor (deferred): orphan episodes (unknown SeriesId) dropped silently; season hebrew all() semantics undocumented
- Task 6: minor (deferred): delete_season with nonexistent season logs misleading "unmonitored season N"
- Task 6: minor (deferred): no test for delete_series unmonitor failure
- Task 6: minor (deferred): Bazarr compares only code2 == lang; normalise he/iw/heb
- Task 6: minor (deferred): 3xx treated as success → JSONDecodeError instead of UpstreamError
- Task 6: minor (deferred): Radarr mid-loop failure omits "already gone" count from actions; Sonarr bulk 404 masks wrong-endpoint 404
- Task 7: minor (deferred): early stop counts total not consecutive failures (slow abort on big libraries during outage)
- Task 7: minor (deferred): NOT_CANDIDATE on transient JW glitch clears confirmation (conservative, loses owner work)
- Task 7: minor (deferred): transient Jellyfin units=[] deletes unit rows incl. never_suggest/user_confirmed
- Task 7: minor (deferred): no test lock released after exception; Bazarr test doesn't prove display-only; Bazarr mutates caller LocalMedia; duplicated provider loops; non-JSON body crashes scan
- Task 8: minor (deferred): re-check uses Title.name (original_title not stored) → title-only JW match may differ from scan; safe direction (no match → skip)
- Task 8: minor (deferred): stale stored verdict after failing re-check (UI keeps offering delete)
- Task 8: minor (deferred): no Jellyfin refresh after partial delete
- Task 8: minor (deferred): requested unit ids get no outcome when whole-series succeeds (UI mapping)
- Task 8: minor (deferred): untested: duplicate ids, unit folded into series, one season failing in series, PartialDeleteError on series path, TMDB fallback in re-check
- Task 9: minor (deferred, MED): non-ASCII apikey → compare_digest TypeError → 500 on every route incl. /auth/state
- Task 9: minor (deferred): ?apikey= leaks into access logs (doc: prefer header)
- Task 9: minor (deferred): bcrypt blocks event loop; no rate limit; username timing oracle
- Task 9: minor (deferred): stateless sessions (logout doesn't revoke); no Secure cookie option
- Task 9: minor (deferred): multi-worker setup race; PUT without apiKey erases stored secret
- Task 9: minor (deferred): no route-walk 401 test; no IPv6 bypass test; /docs /openapi.json unauthenticated; DNS rebinding with bypass/none can read apikey
- Task 10: minor (deferred): no success-path job test; only HTTPException caught around build_clients; no log when scan already running; weak invalid-TZ assert; fragile shutdown test; skipped shows "Failed: Skipped"
- Task 11: minor (deferred): drawer doesn't close when tapping current page; drawerOpen persists across resize; logout doesn't clear query cache; no Escape/focus handling in drawer; no SPA traversal/%00 test; hardcoded header colours; no PUT/DELETE header test
- Task 12: minor (deferred): delete double-submit only guarded by disabled button (backend lock + re-check make 2nd call skip); confirm/never-suggest no pending guard
- Task 12: minor (deferred): dialog can confirm an emptied selection (posts empty body); whole-series GB uses shown units' group size
- Task 13: minor (deferred): pytest from repo root fails collection (ImportError __version__); runs fine from backend/
- Task 13: minor (deferred): library search no debounce/keepPreviousData; "Not configured" detected by string match; no alreadyRunning test
- Task 14: minor (deferred): port hardcoded "7979"; real API key fetched on mount (not on Show); sequential connection saves no partial-success handling; editing mask to "*******" saves it as key; no api.ts 422-array test

## Open decision for the owner

- Seeded Hebrew-subtitle defaults are "yes" for Netflix, Disney+, Apple TV+, yes+ and HOT. JustWatch gives no subtitle data for Israeli subscription offers, so these defaults alone decide the subtitle check and show as verified. Setting them to "usually" routes those titles through Confirm instead.
- Users of auth method "none" or local bypass who reach Sweeparr by hostname must add it under Settings → General → Allowed hosts (otherwise 401).
