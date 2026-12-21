# Customer route estimates

The Android customer app requests an authenticated road quote once both map
points are selected. Estimates are computed by the API from the driving road
route, not a user-entered distance, map-tile data or straight-line distance.
Distance and prices are estimates, Auto and Cab only. Bike remains unbookable.

Server-only settings, both blank by default:

- `ROUTE_OSRM_BASE_URL`: an approved HTTPS origin or internal `http://osrm:5000`
  on an operator-controlled private network. The routing data must cover the
  Madurantakam service area.
- `PLACE_PHOTON_BASE_URL`: an approved Photon HTTPS origin or internal
  `http://photon:2322` on an operator-controlled private network. Optional:
  without it customer map-pin selection still works. Typed search is restricted
  to the configured pilot boundary, or a 30 km Madurantakam search area when
  the boundary is unset.

Use a self-managed or expressly approved provider. Do not use public demo
origins with real customer locations. Do not store precise addresses or
coordinates in proxy/provider access logs; review existing access-log settings,
time limits, rate limits, attribution, data provenance and capacity before
widening access. Changes here do not configure, provision or call a live
provider.

The new `POST /api/v1/rides/route-quote` accepts the four endpoint coordinates
and returns `distance_km`, `duration_minutes`, `route` as latitude/longitude
pairs, and `fares` in rupees (`auto`, `car`). Booking resolves the road route
again and rejects a stale route-required client's distance or fare. When a
router is configured, all bookings use server-derived distance; the old
manual estimate endpoint is disabled. Unconfigured private-demo servers retain
the old behavior only for legacy callers; `route_required: true` cannot use
that fallback.

Before releasing, test an isolated staged API and two physical Android
devices with test accounts: select/edit map points and search Tamil/English,
denied GPS, no route, service boundary, provider unavailable, price/route
change, quote then book, and login/signup returning sessions. Verify configured
provider limits, duplicate bookings, and no automatic payment/real operations.

References: [OSRM Route API](https://project-osrm.org/docs/) and
[Photon API](https://github.com/komoot/photon/blob/master/docs/api-v1.md).

### Two-phone rehearsal

1. Use a separately configured test API and test accounts. On each phone verify
   returning sign-in uses only email and does not reopen the signup form.
   On a new driver account confirm the vehicle details and admin-approval
   screen before allowing it to go online.
2. In the Customer app, pick a landmark or map pin, choose the drop-off,
   verify the road line and estimates, and select Auto or Cab. Moving either
   point must clear the previous fare until the new route returns.
3. With a test-approved driver of that category only, test Go online ->
   Accept -> Arrived -> Start trip -> Complete trip. Confirm the Customer
   sees each status and driver location, with payments still disabled.
4. Bike is visible as unavailable. A one-driver bike rehearsal must use
   a mock or explicitly isolated test setup. Do not register a Bike as an
   Auto/Cab to pass production approval, and do not open real Bike dispatch
   or operations as part of this rehearsal.

## Verified local landmarks and business aliases

`PILOT_POI_CATALOG_JSON` is optional, blank by default. Each entry is an object
with `label`, numeric `latitude` and `longitude`, and optional `aliases` array of
up to eight strings, including Tamil names and known transliterations. Keep it
to verified public landmark/shop/factory names and verified public entrance
pins; do not add private addresses or invent coordinates. Use a single-line
JSON array, no more than 150 entries / 64 KiB. Create the list privately and
verify each map pin before adding it. Do not scrape another service's listings.

Results are restricted to the pilot search area, prefer exact curated names or
aliases, and tolerate one small edit in a longer search word. Results merge
with configured Photon when available without repeating nearby same-name
results. Local search still works by itself; if no place matches, users can
pin a point on the map. This setting does not configure road routing.

## District pickups and a named return exception

The Customer app sends `selection=pickup|dropoff` for place suggestions. With
`PILOT_PICKUP_ONLY=true`, a pickup inside the primary polygon can have a
drop-off outside it, subject to the existing road-distance, service and vehicle
checks. Normal pickups outside remain blocked. Set `PILOT_RETURN_PICKUP_AREA`
only to a separately verified polygon if a named adjacent locality needs a
return option: its outside pickups are valid only to a destination inside
the primary district. This does not open the adjacent district. Search uses
location coordinates, not "Chennai" in a name or postal address. A driver can
finish an accepted outbound ride after leaving the pickup area, but cannot
receive ordinary new pickups outside the configured areas.

The requested rollout policy is Chengalpattu district as primary, with the
verified Ullavoor jurisdiction as the return-only exception. Official references:
[Chengalpattu district map](https://chengalpattu.nic.in/about-district/chengalpattu-district-map/),
[Palur in the Chengalpattu revenue village list](https://chengalpattu.nic.in/administrative-setup/revenue-administration/),
and [Tamil Nadu village LGD list](https://www.tnrd.tn.gov.in/pdf/village_eng.pdf)
(Ullavoor, Walajabad, Kancheepuram, LGD 224518). No unverified circle, buffer,
or coordinates are included. These references identify the jurisdictions;
verify licensed, current boundary geometry before activating either.

Use geometry-only WGS84 GeoJSON (longitude first, latitude second), one
Polygon or MultiPolygon per setting, at most 120 KB each. Preserve holes and
validate both geometries; don't silently simplify across shared village or
district edges. The exception only works with polygon-based pickup-only mode
and an operator-configured road provider. Test both directions and nearby
non-exception pins from the signed staging APK; the code tests are synthetic,
not evidence of local coverage or service permission.
