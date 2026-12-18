# Optional service-area enforcement

**Status: draft implementation, not production-enabled.**

The existing private test behavior remains unchanged when PILOT_SERVICE_AREA is blank. Set it to a verified circular boundary in the form latitude,longitude,radius_km (positive, maximum 50 km). Do not copy synthetic test coordinates into production. An invalid configuration prevents settings validation/startup, rather than silently allowing all rides. No schema migration is needed.

When enabled:
- Create and rematch require both pickup and drop-off coordinates inside the region; incomplete coordinate sets are rejected at schema validation, even if the final field is omitted.
- New dispatch candidates, nearby searches, legacy requests and driver offers are constrained by the API.
- A driver outside the region is recorded unavailable immediately, even within the usual location update interval. The latest location can still be shared for an existing trip.
- Accepting an offer additionally requires the driver to have fresh, accurate, available in-area location and both trip endpoints in-area.
- The driver app distinguishes foreground location sharing from confirmed offer availability. It keeps updating while sharing is enabled and shows when availability is unconfirmed.

Limitations: a circular geofence is not a road-routing boundary, legal license area or anti-location-spoof measure. GPS coordinates are supplied by clients, and a trip between two inside points can cross the boundary. Existing accepted trips remain completable; do not change the boundary mid-pilot without a review of pending and active rides. No scheme ensures driver coverage, pricing compliance or emergency readiness.

## Before activation
1. Confirm actual Madurantakam pilot limits, transport licensing, vehicle categories, driver verification, insurance and operating hours.
2. On staging, choose the boundary and verify pickup/drop-off points at its center, edges, outside, and outside-to-inside.
3. Test Android location flow, stale and denied GPS, exiting/re-entering the boundary, and ongoing assigned ride tracking. Confirm both APKs and explicit error messages.
4. Run PostgreSQL concurrency and backup/restore exercises and inspect dispatch accuracy. Configure observability.
5. Only activate in an approved pilot deployment; keep payment and public operations off until all applicable release gates are satisfied.
