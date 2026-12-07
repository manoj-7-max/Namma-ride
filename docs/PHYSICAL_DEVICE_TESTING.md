# Physical Android device checklist

Record device model, Android version, APK SHA-256, build run URL, tester and timestamp.

- Clean install both apps; verify branding, launch, HTTPS-only API and OTP registration.
- Test permission allow/deny/deny-forever, GPS off, low accuracy and app backgrounding.
- Complete customer → matching → driver accept → arrived → started → completed → history → rating.
- Test Auto/Car/Bike estimates (Bike clearly demo-only), no driver, reject, timeout/rematch and both cancellations.
- Attempt simultaneous accept from two drivers; only one must succeed.
- Interrupt network and restart apps during each active state; verify recovery without duplicate booking.
- Verify unapproved/suspended/offline drivers receive no usable offer.
- Verify Tamil/English content where implemented, large text, screen reader labels and low-end performance.
- Confirm location stops after offline/completion and no OTP/token/location appears in logs.

No physical-device execution has been claimed by automation.
