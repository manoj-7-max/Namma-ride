# Private-pilot distance fare estimates

The backend, not the Flutter apps, calculates and persists the estimated fare.
Both the estimate and booking routes use the same distance-only formula:
base fare + per-km rate × distance beyond the included distance. Existing
estimates on already booked rides are not recalculated.

| Vehicle | Base fare | Included distance | Additional km | Example |
| --- | ---: | ---: | ---: | --- |
| Auto (official distance baseline) | ₹50 | 1.8 km | ₹25 | 2.8 km → ₹75 |
| Cab (proposed, pilot only) | ₹90 | 1 km | ₹30 | 2 km → ₹120 |
| Bike (demo only) | ₹30 | 1 km | ₹10 | 2 km → ₹40 |

`FARE_<AUTO|CAR|BIKE>_BASE_PAISE`, `FARE_<AUTO|CAR|BIKE>_INCLUDED_TENTHS_KM`
and `FARE_<AUTO|CAR|BIKE>_PER_KM_PAISE` are validated server environment
settings. The request currently supplies an estimated distance rounded to
the nearest tenth of a kilometre; this is **not** verified road distance.
No production charge or payment is taken. Bike remains selectable only for
the existing private demo and is not authorized for public operations.

## Auto tariff and proposed pilot discount

[Tamil Nadu Gazette G.O.Ms.No.366 of 27 October 2026](https://stationeryprinting.tn.gov.in/extraordinary/2026/466_Ex_II_2_2026.pdf)
covers contract-carriage auto-rickshaws in Chennai and other regions of the
state. Its regular distance baseline is the default above. The order also
lists ₹1/minute waiting, a 1.5× night fare between 22:00 and 05:00, and
ghat rates of ₹60 base and ₹30/additional km. These estimates do not
apply waiting, night or ghat charges because the pilot does not have
trusted metering or applicability checks. Before launch, confirm meter
rounding, time boundaries and any applicable aggregator fare requirements.

The requested ₹40 auto base is below the ₹50 Gazette minimum. To demo that
proposal privately and with no real fares collected, override
`FARE_AUTO_BASE_PAISE=4000` on an **isolated non-production backend** only.
The official ₹50 baseline remains the default; this document does not
authorize any pricing discount in public operation.

## Public operation gates

[MoRTH Motor Vehicle Aggregator Guidelines 2025, clauses 17 and 23](https://morth.nic.in/sites/default/files/circulars_document/MV-Aggregators-Guidelines-2025%20-%20English%20and%20Hindi.pdf)
describe fare rules and state authorization of non-transport motorcycles.
They do not establish Tamil Nadu authorization for Namma Ride. Before
any public service, verify the applicable state/authority rules, aggregator
licence, vehicle-category permits and insurance, authorized fare and
discounts, route distance, and final fare handling. Do not activate public
bike rides absent the applicable approval. No public or payment flags
are changed by these pilot estimates.
