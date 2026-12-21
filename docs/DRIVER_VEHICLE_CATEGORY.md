# Verified driver vehicle categories

Admin opens Drivers, selects Auto or Car, confirms that the vehicle documents and category were checked and selects Verify category and approve. The API requires a registration number and explicit verification when assigning a category. Assignment is recorded in the Admin audit. Customers and drivers cannot assign categories through the API.

Existing drivers keep their registration, approval flag and history. Migration 0013 adds a nullable category with no guessed backfill. Until an Admin verifies a category, those drivers cannot receive or accept new bookings or go online. Already assigned rides can still advance to completion or cancellation. Run the migration during an approved window, then verify existing drivers before restoring offer availability.

Dispatch, nearby searches, legacy request lists and final acceptance enforce the verified category. A Car request cannot be accepted by an Auto driver even with a stale session or a guessed ride ID. Admin cannot change category while a ride is accepted, arrived or started, or while an unexpired offer is pending. Finish or cancel the ride or let the offer expire first. Bike remains unavailable.

The approval route accepts approved, optional vehicle_category (auto or car) and vehicle_verified. A new category requires vehicle_verified=true. Revoking approval preserves the verified category. Nearby searches accept vehicle_category with auto as the compatibility default. Existing APKs already send the booking category and remain compatible. Driver self-reported signup data is not a verification source.

Rollback removes only the new category column and constraint. Keep traffic closed if rolling back to a backend without category matching. Downgrading loses the verified assignments and requires re-verification after a later upgrade.
