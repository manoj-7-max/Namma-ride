import 'dart:async';
import 'dart:convert';

import 'package:flutter_map/flutter_map.dart';
import 'package:geolocator/geolocator.dart';
import 'package:http/http.dart' as http;
import 'package:latlong2/latlong.dart';
import 'package:material_ui/material_ui.dart';

import 'api.dart';
import 'google_identity.dart';
import 'premium_welcome.dart';
import 'trip_picker.dart';
import 'session_vault.dart';

void main() => runApp(const NammaRideCustomerApp());

class NammaRideCustomerApp extends StatelessWidget {
  const NammaRideCustomerApp({super.key, this.client});
  final http.Client? client;

  @override
  Widget build(BuildContext context) => MaterialApp(
    title: 'Namma Ride Customer',
    debugShowCheckedModeBanner: false,
    theme: ThemeData(
      colorSchemeSeed: const Color(0xFF283575),
      useMaterial3: true,
      inputDecorationTheme: const InputDecorationTheme(
        border: UnderlineInputBorder(),
        filled: true,
        fillColor: Color(0x00000000),
        contentPadding: EdgeInsets.symmetric(vertical: 16, horizontal: 8),
      ),
    ),
    home: CustomerHome(client: client),
  );
}

class CustomerHome extends StatefulWidget {
  const CustomerHome({
    super.key,
    this.client,
    this.sessionVault = const AndroidSessionVault(),
    this.emailSignIn = useEmailSignIn,
    this.serverBase = const String.fromEnvironment('API_BASE_URL'),
  });
  final SessionVault sessionVault;
  final bool emailSignIn;
  final String serverBase;
  final http.Client? client;
  @override
  State<CustomerHome> createState() => _CustomerHomeState();
}

class _CustomerHomeState extends State<CustomerHome> {
  late final server = TextEditingController(text: widget.serverBase);
  final phone = TextEditingController();
  final contactPhone = TextEditingController();
  final name = TextEditingController();
  final otp = TextEditingController();
  final mapController = MapController();
  String? pickupLabel;
  String? dropoffLabel;
  bool selectingPickup = true;
  RoadQuote? roadQuote;
  String? routeError;
  bool quotingRoute = false;
  int routeRevision = 0;
  late final http.Client httpClient = widget.client ?? http.Client();
  CustomerApi? api;
  int? challengeId;
  String? userName;
  List<Map<String, dynamic>> rides = [];
  late String message = widget.emailSignIn
      ? ''
      : 'Register or sign in with your phone number.';
  String vehicleCategory = 'auto';
  bool busy = false;
  bool showEmailStep = false;
  bool signingUp = false;
  bool restoringSession = false;
  bool restoreUnavailable = false;
  bool emailOtpSession = false;
  bool googleLinked = false;
  LatLng? pickupPoint;
  LatLng? dropoffPoint;
  Timer? polling;
  Timer? reconnectTimer;
  StreamSubscription<Map<String, dynamic>>? liveEvents;
  int? watchedRideId;
  int lastEventId = 0;

  @override
  void initState() {
    super.initState();
    if (supportsSecureSession) unawaited(restoreSession());
  }

  @override
  void dispose() {
    contactPhone.dispose();
    mapController.dispose();
    for (final controller in [server, phone, name, otp]) {
      controller.dispose();
    }
    if (widget.client == null) httpClient.close();
    polling?.cancel();
    reconnectTimer?.cancel();
    liveEvents?.cancel();
    super.dispose();
  }

  bool get supportsSecureSession =>
      widget.emailSignIn && Uri.tryParse(widget.serverBase)?.scheme == 'https';

  Future<void> restoreSession() async {
    setState(() {
      restoringSession = true;
      restoreUnavailable = false;
    });
    try {
      final raw = await widget.sessionVault.read();
      if (raw == null || !mounted) return;
      final stored = jsonDecode(raw) as Map<String, dynamic>;
      final token = stored['token'] as String?;
      final cachedUser = stored['user'] as Map<String, dynamic>?;
      final candidate = CustomerApi(
        widget.serverBase,
        httpClient,
        emailSignIn: true,
      );
      if (stored['server'] != candidate.base ||
          token == null ||
          token.isEmpty ||
          cachedUser?['role'] != 'customer') {
        await widget.sessionVault.clear();
        return;
      }
      candidate.token = token;
      Map<String, dynamic> user;
      try {
        user = await candidate.readSession();
      } on ApiException catch (error) {
        if (error.statusCode != 404) rethrow;
        // Older servers validate the same signed session on the rides endpoint.
        await candidate.rides();
        user = cachedUser!;
      }
      if (user['role'] != 'customer' ||
          user['is_active'] == false ||
          user['driver_suspended'] == true) {
        await widget.sessionVault.clear();
        return;
      }
      if (!mounted) return;
      api = candidate;
      await finishSignIn({'user': user}, emailOtp: false, persist: false);
    } on ApiException catch (error) {
      if (error.statusCode == 401 || error.statusCode == 403) {
        await clearStoredSession();
        if (mounted) {
          setState(() {
            api = null;
            message = 'Your session ended. Sign in again.';
          });
        }
      } else if (mounted && !loggedIn) {
        setState(() => restoreUnavailable = true);
      }
    } on FormatException {
      await clearStoredSession();
    } on TypeError {
      await clearStoredSession();
    } catch (_) {
      if (mounted && !loggedIn) {
        // Unsupported platform or temporary offline: never show a fake session.
        setState(() => restoreUnavailable = true);
      }
    } finally {
      if (mounted) setState(() => restoringSession = false);
    }
  }

  Future<bool> clearStoredSession() async {
    if (!supportsSecureSession) return true;
    try {
      await widget.sessionVault.clear();
      return true;
    } catch (_) {
      return false;
    }
  }

  bool get loggedIn => api?.token != null;
  Future<void> signOut() async {
    final cleared = await clearStoredSession();
    polling?.cancel();
    if (!mounted) return;
    reconnectTimer?.cancel();
    await liveEvents?.cancel();
    var revoked = false;
    try {
      await api?.logout().timeout(const Duration(seconds: 4));
      revoked = true;
    } on ApiException catch (error) {
      revoked = error.statusCode == 401;
    } catch (_) {
      // Local sign-out must still finish if the API is unreachable.
    }
    if (!mounted) return;
    setState(() {
      api = null;
      showEmailStep = false;
      signingUp = false;
      emailOtpSession = false;
      googleLinked = false;
      liveEvents = null;
      watchedRideId = null;
      lastEventId = 0;
      challengeId = null;
      rides = [];
      pickupPoint = null;
      dropoffPoint = null;
      pickupLabel = null;
      dropoffLabel = null;
      selectingPickup = true;
      clearQuote();
      vehicleCategory = 'auto';

      name.clear();
      phone.clear();
      contactPhone.clear();
      otp.clear();
      message = cleared ? 'Signed out.' : 'Signed out here, but secure storage could not be cleared. Retry below.';
      if (cleared && !revoked) {
        message = 'Signed out here. Server logout could not be confirmed.';
      }
      restoreUnavailable = !cleared;
    });
  }

  String? serverError() {
    final uri = Uri.tryParse(server.text.trim());
    return uri == null ||
            !['http', 'https'].contains(uri.scheme) ||
            uri.host.isEmpty
        ? 'Enter a valid API URL.'
        : null;
  }

  Future<void> run(Future<void> Function() action) async {
    setState(() => busy = true);
    try {
      await action();
    } on ApiException catch (error) {
      if (error.statusCode == 401 && loggedIn) await signOut();
      if (mounted) setState(() => message = error.message);
    } catch (_) {
      setState(() => message = 'Cannot reach the private test server.');
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  Future<void> requestReturningOtp() => run(sendReturningOtp);

  Future<void> sendReturningOtp() async {
    if (!RegExp(r'^[^\s@]+@[^\s@]+\.[^\s@]+$').hasMatch(phone.text.trim())) {
      setState(() => message = 'Enter a valid email address.');
      return;
    }
    if (!supportsSecureSession) {
      setState(() => message = 'A secure sign-in server is required.');
      return;
    }
    api = CustomerApi(server.text, httpClient, emailSignIn: true);
    try {
      final result = await api!.requestReturningCode(phone.text.trim());
      if (!mounted) return;
      setState(() {
        challengeId = result['challenge_id'] as int;
        otp.clear();
        message = 'Check your email for the sign-in code.';
      });
    } on ApiException catch (error) {
      if (error.statusCode != 404) rethrow;
      if (!mounted) return;
      setState(() {
        message = 'Sign-in is temporarily unavailable. Please try again later.';
      });
    }
  }

  Future<void> requestOtp() => run(() async {
    final error = serverError();
    if (error != null ||
        phone.text.trim().isEmpty ||
        name.text.trim().isEmpty) {
      setState(
        () => message =
            error ??
            (widget.emailSignIn
                ? 'Email and name are required.'
                : 'Phone and name are required.'),
      );
      return;
    }
    if (widget.emailSignIn) {
      if (!supportsSecureSession ||
          !RegExp(r'^[^\s@]+@[^\s@]+\.[^\s@]+$').hasMatch(phone.text.trim())) {
        setState(() {
          message = supportsSecureSession
              ? 'Enter a valid email address.'
              : 'A secure sign-in server is required.';
        });
        return;
      }
      final digits = contactPhone.text.replaceAll(RegExp(r'[^0-9]'), '');
      if (digits.length < 10 || digits.length > 15) {
        setState(() => message = 'Enter a valid mobile number.');
        return;
      }
    }
    api = CustomerApi(server.text, httpClient, emailSignIn: widget.emailSignIn);
    final result = await api!.requestOtp(
      phone: phone.text.trim(),
      name: name.text.trim(),
      contactPhone: contactPhone.text.trim().isEmpty
          ? null
          : contactPhone.text.trim(),
    );
    setState(() {
      challengeId = result['challenge_id'] as int;
      otp.clear();
      message = widget.emailSignIn
          ? 'Check your email for the sign-in code.'
          : 'OTP requested. Ask the private-test operator for the code.';
    });
  });

  Future<void> verifyOtp() => run(() async {
    if (challengeId == null || !RegExp(r'^\d{6}$').hasMatch(otp.text)) {
      setState(() => message = 'Enter the six-digit OTP.');
      return;
    }
    try {
      final result = await api!.verifyOtp(
        challengeId: challengeId!,
        phone: phone.text.trim(),
        otp: otp.text,
      );
      await finishSignIn(result, emailOtp: widget.emailSignIn);
    } on ApiException catch (error) {
      if (!widget.emailSignIn ||
          error.statusCode != 422 ||
          error.message != 'Create an account to continue') {
        rethrow;
      }
      if (!mounted) return;
      setState(() {
        challengeId = null;
        signingUp = true;
        showEmailStep = false;
        otp.clear();
        message = 'No account yet. Add your details to create one.';
      });
    }
  });

  Future<void> signInWithGoogle() => run(() async {
    final idToken = await requestGoogleIdToken(server.text);
    if (idToken == null || !mounted) return;
    api = CustomerApi(server.text, httpClient, emailSignIn: widget.emailSignIn);
    final result = await api!.googleLogin(idToken);
    await finishSignIn(result, emailOtp: false);
  });

  Future<void> linkGoogle() => run(() async {
    final idToken = await requestGoogleIdToken(server.text);
    if (idToken == null || !mounted) return;
    await api!.linkGoogle(idToken);
    if (!mounted) return;
    setState(() {
      googleLinked = true;
      message = 'Google linked. You can use it next time you sign in.';
    });
  });

  Future<void> unlinkGoogle() async {
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: const Text('Unlink Google?'),
        content: const Text(
          'This signs out other Google sessions. Email sign-in stays available.',
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(dialogContext, false),
            child: const Text('Keep linked'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(dialogContext, true),
            child: const Text('Unlink'),
          ),
        ],
      ),
    );
    if (confirmed != true || !mounted) return;
    await run(() async {
      await api!.unlinkGoogle();
      if (!mounted) return;
      setState(() {
        googleLinked = false;
        message = 'Google unlinked. Other Google sessions have ended.';
      });
    });
  }

  Future<void> finishSignIn(
    Map<String, dynamic> result, {
    required bool emailOtp,
    bool persist = true,
  }) async {
    if (!mounted) return;
    final user = result['user'] as Map<String, dynamic>;
    bool storageIssue = false;
    if (persist && supportsSecureSession && user['role'] == 'customer') {
      try {
        await widget.sessionVault.write(
          jsonEncode({'server': api!.base, 'token': api!.token, 'user': user}),
        );
      } catch (_) {
        storageIssue = true;
      }
    }
    if (!mounted) return;
    setState(() {
      emailOtpSession = emailOtp;
      googleLinked = user['google_linked'] == true;
      userName = user['display_name'] as String;
      message = 'Signed in. You can book a demo ride.';
    });
    await refresh();
    if (storageIssue && mounted) {
      setState(
        () => message = 'Signed in. This device could not save the session.',
      );
    }
    polling?.cancel();
    polling = Timer.periodic(const Duration(seconds: 8), (_) async {
      if (!mounted || busy) return;
      try {
        await refresh();
      } catch (_) {
        if (mounted) {
          setState(() => message = 'Offline · retrying status sync…');
        }
      }
    });
  }

  Future<void> refresh() async {
    final result = await api!.rides();
    if (mounted) setState(() => rides = result);
    startLiveUpdates(result);
  }

  void startLiveUpdates(List<Map<String, dynamic>> currentRides) {
    Map<String, dynamic>? active;
    for (final ride in currentRides) {
      if ([
        'matching',
        'accepted',
        'arrived',
        'started',
      ].contains(ride['status'])) {
        active = ride;
        break;
      }
    }
    final rideId = active?['id'] as int?;
    if (rideId == null) {
      liveEvents?.cancel();
      liveEvents = null;
      watchedRideId = null;
      return;
    }
    if (watchedRideId == rideId && liveEvents != null) return;
    liveEvents?.cancel();
    reconnectTimer?.cancel();
    watchedRideId = rideId;
    liveEvents = api!
        .watchEvents(rideId, afterId: lastEventId)
        .listen(
          (event) {
            lastEventId = event['id'] as int? ?? lastEventId;
            refresh().catchError((_) {});
          },
          onError: (_) => scheduleReconnect(),
          onDone: scheduleReconnect,
        );
  }

  void scheduleReconnect() {
    liveEvents = null;
    reconnectTimer?.cancel();
    reconnectTimer = Timer(const Duration(seconds: 3), () {
      if (mounted && watchedRideId != null) {
        final id = watchedRideId!;
        watchedRideId = null;
        startLiveUpdates(rides.where((ride) => ride['id'] == id).toList());
      }
    });
  }

  void clearQuote() {
    routeRevision++;
    roadQuote = null;
    routeError = null;
    quotingRoute = false;
  }

  void setTripPoint(bool isPickup, LatLng point, String label) {
    setState(() {
      if (isPickup) {
        pickupPoint = point;
        pickupLabel = label;
      } else {
        dropoffPoint = point;
        dropoffLabel = label;
      }
      selectingPickup = pickupPoint == null || dropoffPoint != null;
      clearQuote();
      message = '';
    });
    unawaited(refreshRouteQuote());
  }

  Future<void> pickPlace(bool isPickup) async {
    final client = api;
    if (client == null || busy) return;
    final result = await showModalBottomSheet<TripPlace>(
      context: context,
      isScrollControlled: true,
      useSafeArea: true,
      builder: (_) => TripPicker(
        title: isPickup ? 'Choose pickup' : 'Where to?',
        search: (query) => client.searchPlaces(query, dropoff: !isPickup),
      ),
    );
    if (!mounted || api != client) return;
    if (result == null) {
      setState(() => selectingPickup = isPickup);
      return;
    }
    setTripPoint(isPickup, result.point, result.label);
    mapController.move(result.point, 14);
  }

  Future<void> refreshRouteQuote() async {
    final from = pickupPoint;
    final to = dropoffPoint;
    final client = api;
    if (from == null || to == null || client == null) return;
    final revision = ++routeRevision;
    setState(() {
      roadQuote = null;
      routeError = null;
      quotingRoute = true;
    });
    bool stillCurrent() =>
        mounted && api == client && revision == routeRevision;
    try {
      final data = await client.routeQuote(
        pickupLatitude: from.latitude,
        pickupLongitude: from.longitude,
        dropoffLatitude: to.latitude,
        dropoffLongitude: to.longitude,
      );
      final quote = RoadQuote.fromJson(data);
      if (stillCurrent()) {
        setState(() => roadQuote = quote);
        mapController.fitCamera(
          CameraFit.bounds(
            bounds: LatLngBounds.fromPoints([from, to, ...quote.points]),
            padding: const EdgeInsets.all(36),
            maxZoom: 16,
          ),
        );
      }
    } on ApiException catch (error) {
      if (stillCurrent()) {
        setState(
          () => routeError = error.statusCode == 422 || error.statusCode == 503
              ? (error.message == 'Request failed'
                    ? 'Could not get a road fare. Please retry.'
                    : error.message)
              : 'Could not get a road fare. Check your connection and retry.',
        );
      }
    } catch (_) {
      if (stillCurrent()) {
        setState(() => routeError = 'Could not get a road fare. Please retry.');
      }
    } finally {
      if (stillCurrent()) setState(() => quotingRoute = false);
    }
  }

  Future<void> book() => run(() async {
    final quote = roadQuote;
    final from = pickupPoint;
    final to = dropoffPoint;
    final price = quote?.fares[vehicleCategory];
    if (quote == null || from == null || to == null || price == null) return;
    Map<String, dynamic> ride;
    try {
      ride = await api!.book(
        pickup: pickupLabel!,
        dropoff: dropoffLabel!,
        distance: quote.distanceKm,
        quotedFare: price,
        pickupLatitude: from.latitude,
        pickupLongitude: from.longitude,
        dropoffLatitude: to.latitude,
        dropoffLongitude: to.longitude,
        vehicleCategory: vehicleCategory,
      );
    } on ApiException catch (error) {
      if (!mounted ||
          error.statusCode != 409 ||
          !error.message.toLowerCase().contains('route estimate changed')) {
        rethrow;
      }
      await refreshRouteQuote();
      if (mounted) {
        setState(
          () => message = 'Fare refreshed. Review it before requesting again.',
        );
      }
      return;
    }
    if (!mounted) return;
    setState(() {
      clearQuote();
      message =
          'Ride #${ride['id']} requested. Estimated fare ₹${ride['estimated_fare_rupees']} (demo only).';
    });
    await refresh();
  });

  Future<void> useCurrentLocation() => run(() async {
    if (!await Geolocator.isLocationServiceEnabled()) {
      setState(
        () => message = 'GPS is off. Enable location services or tap the map.',
      );
      return;
    }
    var permission = await Geolocator.checkPermission();
    if (permission == LocationPermission.denied) {
      permission = await Geolocator.requestPermission();
    }
    if (permission == LocationPermission.denied ||
        permission == LocationPermission.deniedForever) {
      setState(
        () => message =
            'Location permission denied. You can select points on the map.',
      );
      return;
    }
    final position = await Geolocator.getCurrentPosition().timeout(
      const Duration(seconds: 10),
    );
    if (!mounted) return;
    final point = LatLng(position.latitude, position.longitude);
    setTripPoint(true, point, 'Current location');
    mapController.move(point, 15);
  });

  Future<void> cancel(int id) => run(() async {
    await api!.cancel(id);
    setState(() => message = 'Ride #$id cancelled.');
    await refresh();
  });

  @override
  Widget build(BuildContext context) {
    if (restoringSession) {
      return const Scaffold(body: Center(child: CircularProgressIndicator()));
    }
    if (!loggedIn && widget.emailSignIn) {
      return PremiumWelcome(
        isDriver: false,
        fields: restoreUnavailable
            ? [
                const Text(
                  'Could not verify your saved session. Check your connection.',
                ),
                FilledButton(
                  onPressed: restoreSession,
                  child: const Text('Retry saved session'),
                ),
                TextButton(
                  onPressed: () async {
                    final cleared = await clearStoredSession();
                    if (mounted) setState(() => restoreUnavailable = !cleared);
                  },
                  child: const Text('Forget session and sign in'),
                ),
              ]
            : authForm(),
        message: message,
      );
    }
    return dashboardScaffold(context);
  }

  Widget dashboardScaffold(BuildContext context) => Scaffold(
    appBar: AppBar(
      title: const Text('Namma Ride'),
      actions: [
        if (loggedIn)
          IconButton(
            tooltip: 'Log out',
            onPressed: busy ? null : signOut,
            icon: const Icon(Icons.logout),
          ),
      ],
    ),
    bottomNavigationBar: loggedIn
        ? SafeArea(
            minimum: const EdgeInsets.fromLTRB(16, 6, 16, 10),
            child: FilledButton(
              onPressed: busy || roadQuote?.fares[vehicleCategory] == null
                  ? null
                  : book,
              child: Text(
                roadQuote?.fares[vehicleCategory] == null
                    ? 'Request demo ride'
                    : 'Request ${vehicleCategory == 'auto' ? 'Auto' : 'Cab'} · ${formatFare(roadQuote!.fares[vehicleCategory]!)}',
              ),
            ),
          )
        : null,
    body: SafeArea(
      child: ListView(
        keyboardDismissBehavior: ScrollViewKeyboardDismissBehavior.onDrag,
        padding: const EdgeInsets.all(16),
        children: [
          if (!widget.emailSignIn)
            const Chip(label: Text('PRIVATE TEST · PHASE 3')),
          if (!loggedIn) ...[
            ...authForm(),
            const SizedBox(height: 16),
            statusMessage(),
          ] else
            ...rideDashboard(),
          const SizedBox(height: 20),
          if (loggedIn || !widget.emailSignIn)
            Text(
              'No real payments or public ride operations.',
              style: Theme.of(context).textTheme.bodySmall,
            ),
        ],
      ),
    ),
  );

  Widget statusMessage() => Semantics(
    liveRegion: true,
    child: Text(message, key: const Key('message')),
  );

  void continueFromMobile() {
    final digits = contactPhone.text.replaceAll(RegExp(r'[^0-9]'), '');
    if (digits.length < 10 || digits.length > 15) {
      setState(() => message = 'Enter a valid mobile number to continue.');
      return;
    }
    setState(() {
      showEmailStep = true;
      message = '';
    });
  }

  List<Widget> authForm() => [
    if (!widget.emailSignIn)
      TextField(
        controller: server,
        decoration: const InputDecoration(labelText: 'Private API URL'),
      ),
    if (challengeId == null) ...[
      if (widget.emailSignIn) ...[
        Text(
          signingUp ? 'Create your account' : 'Welcome back',
          style: const TextStyle(fontSize: 22, fontWeight: FontWeight.w700),
        ),
        const SizedBox(height: 4),
        Text(
          !signingUp
              ? 'Enter your email to receive a six-digit code.'
              : (showEmailStep
                    ? 'Step 2 of 2 · Your email and name'
                    : 'Step 1 of 2 · Your contact number'),
        ),
      ],
      if (widget.emailSignIn && signingUp && !showEmailStep) ...[
        const SizedBox(height: 10),
        TextField(
          controller: contactPhone,
          keyboardType: TextInputType.phone,
          autofillHints: const [AutofillHints.telephoneNumber],
          enabled: !busy,
          decoration: const InputDecoration(
            labelText: 'Mobile number',
            prefixIcon: Icon(Icons.phone_android_rounded),
          ),
        ),
        const SizedBox(height: 8),
        const Text('We send your sign-in code to your email, not SMS.'),
      ],
      const SizedBox(height: 10),
      if (!widget.emailSignIn || !signingUp || showEmailStep)
        TextField(
          controller: phone,
          enabled: !busy,
          autofillHints: widget.emailSignIn
              ? const [AutofillHints.email]
              : null,
          keyboardType: widget.emailSignIn
              ? TextInputType.emailAddress
              : TextInputType.phone,
          decoration: InputDecoration(
            labelText: widget.emailSignIn ? 'Email address' : 'Phone number',
            prefixIcon: Icon(
              widget.emailSignIn ? Icons.mail_outline : Icons.phone_outlined,
            ),
          ),
        ),
      if (widget.emailSignIn && signingUp && !showEmailStep) ...[
        const SizedBox(height: 12),
        FilledButton(
          onPressed: busy ? null : continueFromMobile,
          child: const Text('Continue'),
        ),
        TextButton(
          onPressed: busy
              ? null
              : () => setState(() {
                  signingUp = false;
                  message = '';
                }),
          child: const Text('Back to sign in'),
        ),
      ] else if (widget.emailSignIn && !signingUp) ...[
        const SizedBox(height: 12),
        FilledButton(
          onPressed: busy ? null : requestReturningOtp,
          child: const Text('Email me a sign-in code'),
        ),
        TextButton(
          onPressed: busy
              ? null
              : () => setState(() {
                  signingUp = true;
                  showEmailStep = false;
                  message = 'Enter your details to create an account.';
                }),
          child: const Text('Create an account'),
        ),
      ] else ...[
        const SizedBox(height: 10),
        TextField(
          controller: name,
          enabled: !busy,
          textCapitalization: TextCapitalization.words,
          decoration: const InputDecoration(labelText: 'Full name'),
        ),
        const SizedBox(height: 10),
        if (widget.emailSignIn && signingUp)
          TextButton(
            onPressed: busy
                ? null
                : () => setState(() {
                    showEmailStep = false;
                    message = '';
                  }),
            child: const Text('Edit mobile number'),
          ),
        if (widget.emailSignIn && signingUp)
          TextButton(
            onPressed: busy
                ? null
                : () => setState(() {
                    signingUp = false;
                    showEmailStep = false;
                    message = '';
                  }),
            child: const Text('Back to sign in'),
          ),
        const SizedBox(height: 12),
        FilledButton(
          onPressed: busy ? null : requestOtp,
          child: Text(
            widget.emailSignIn ? 'Email me a code' : 'Request test OTP',
          ),
        ),
      ],
      if (widget.emailSignIn && !signingUp && googleSignInAvailable) ...[
        const SizedBox(height: 12),
        Tooltip(
          message: googleSignInAvailable
              ? 'First use: sign in with email OTP, then link Google.'
              : 'Google sign-in is not configured yet. Use email instead.',
          child: OutlinedButton.icon(
            onPressed: busy || !googleSignInAvailable ? null : signInWithGoogle,
            icon: const Icon(Icons.account_circle_outlined),
            label: const Text('Continue with Google'),
          ),
        ),
      ],
    ],
    if (challengeId != null) ...[
      Text('Code requested for ${phone.text.trim()}'),
      const SizedBox(height: 10),
      TextField(
        controller: otp,
        enabled: !busy,
        autofillHints: const [AutofillHints.oneTimeCode],
        keyboardType: TextInputType.number,
        decoration: const InputDecoration(labelText: 'Six-digit OTP'),
      ),
      const SizedBox(height: 10),
      FilledButton(
        onPressed: busy ? null : verifyOtp,
        child: const Text('Verify and sign in'),
      ),
      Wrap(
        spacing: 8,
        children: [
          TextButton(
            onPressed: busy
                ? null
                : () => setState(() {
                    challengeId = null;
                    otp.clear();
                    message = 'Edit your details and request a fresh code.';
                  }),
            child: const Text('Edit details'),
          ),
          TextButton(
            onPressed: busy
                ? null
                : widget.emailSignIn && !signingUp
                ? requestReturningOtp
                : requestOtp,
            child: const Text('Request new code'),
          ),
        ],
      ),
    ],
  ];

  List<Widget> rideDashboard() => [
    if (emailOtpSession && googleLinked)
      TextButton.icon(
        onPressed: busy ? null : unlinkGoogle,
        icon: const Icon(Icons.link_off),
        label: const Text('Unlink Google account'),
      ),
    if (emailOtpSession && googleSignInAvailable && !googleLinked)
      OutlinedButton.icon(
        onPressed: busy ? null : linkGoogle,
        icon: const Icon(Icons.link),
        label: const Text('Link Google account'),
      ),
    Text(
      'Vanakkam, $userName!',
      style: Theme.of(context).textTheme.titleMedium,
    ),
    const SizedBox(height: 6),
    Text('Where to?', style: Theme.of(context).textTheme.headlineMedium),
    const SizedBox(height: 10),
    Card(
      margin: EdgeInsets.zero,
      child: Column(
        children: [
          ListTile(
            key: const Key('pickup-place'),
            leading: const Icon(Icons.trip_origin),
            title: Text(pickupLabel ?? 'Choose pickup'),
            trailing: IconButton(
              tooltip: 'Use my location for pickup',
              onPressed: busy ? null : useCurrentLocation,
              icon: const Icon(Icons.my_location),
            ),
            onTap: busy ? null : () => pickPlace(true),
          ),
          const Divider(height: 1),
          ListTile(
            key: const Key('dropoff-place'),
            leading: const Icon(Icons.place_outlined),
            title: Text(dropoffLabel ?? 'Choose drop-off'),
            trailing: const Icon(Icons.search),
            onTap: busy ? null : () => pickPlace(false),
          ),
        ],
      ),
    ),
    const SizedBox(height: 12),
    ClipRRect(
      borderRadius: BorderRadius.circular(20),
      child: SizedBox(
        height: 230,
        child: FlutterMap(
          mapController: mapController,
          options: MapOptions(
            initialCenter: const LatLng(12.511, 79.884),
            initialZoom: 13,
            onTap: (_, point) {
              if (busy) return;
              setTripPoint(
                selectingPickup,
                point,
                selectingPickup ? 'Pickup pin' : 'Drop-off pin',
              );
            },
          ),
          children: [
            TileLayer(
              urlTemplate: 'https://tile.openstreetmap.org/{z}/{x}/{y}.png',
              userAgentPackageName: 'in.nammaride.namma_ride_customer.pilot',
            ),
            if (roadQuote != null && roadQuote!.points.length >= 2)
              PolylineLayer(
                polylines: [
                  Polyline(
                    points: roadQuote!.points,
                    color: const Color(0xff204ad2),
                    strokeWidth: 5,
                  ),
                ],
              ),
            MarkerLayer(
              markers: [
                if (pickupPoint != null)
                  Marker(
                    point: pickupPoint!,
                    child: const Icon(
                      Icons.trip_origin,
                      color: Color(0xff176344),
                    ),
                  ),
                if (dropoffPoint != null)
                  Marker(
                    point: dropoffPoint!,
                    child: const Icon(
                      Icons.location_on,
                      color: Color(0xff204ad2),
                    ),
                  ),
              ],
            ),
            const RichAttributionWidget(
              attributions: [
                TextSourceAttribution('OpenStreetMap contributors'),
              ],
            ),
          ],
        ),
      ),
    ),
    const SizedBox(height: 8),
    Wrap(
      spacing: 8,
      children: [
        ChoiceChip(
          label: const Text('Pickup pin'),
          selected: selectingPickup,
          onSelected: busy
              ? null
              : (_) => setState(() => selectingPickup = true),
        ),
        ChoiceChip(
          label: const Text('Drop-off pin'),
          selected: !selectingPickup,
          onSelected: busy
              ? null
              : (_) => setState(() => selectingPickup = false),
        ),
      ],
    ),
    const SizedBox(height: 6),
    Text(
      'Tap the map to place the ${selectingPickup ? 'pickup' : 'drop-off'} pin.',
    ),
    const SizedBox(height: 16),
    Text('Choose a ride', style: Theme.of(context).textTheme.titleLarge),
    if (quotingRoute) ...[
      const SizedBox(height: 12),
      const LinearProgressIndicator(),
      const SizedBox(height: 6),
      const Text('Checking road distance and fares…'),
    ] else if (routeError != null) ...[
      Text(routeError!),
      TextButton(onPressed: refreshRouteQuote, child: const Text('Retry fare')),
    ] else if (roadQuote != null) ...[
      Text(
        '${roadQuote!.distanceKm.toStringAsFixed(1)} km by road'
        '${roadQuote!.durationMinutes == null ? '' : ' · about ${roadQuote!.durationMinutes} min'}',
      ),
    ] else if (pickupPoint == null || dropoffPoint == null) ...[
      const Text('Select pickup and drop-off to see fares.'),
    ] else ...[
      TextButton(
        onPressed: refreshRouteQuote,
        child: const Text('Refresh fare'),
      ),
    ],
    const SizedBox(height: 8),
    vehicleOption('auto', 'Auto', Icons.electric_rickshaw_outlined),
    vehicleOption('car', 'Cab', Icons.local_taxi_outlined),
    vehicleOption('bike', 'Bike', Icons.two_wheeler_outlined),
    const SizedBox(height: 20),
    statusMessage(),
    const SizedBox(height: 8),
    Text('Your rides', style: Theme.of(context).textTheme.titleLarge),
    if (rides.isEmpty) const Text('Your ride requests will appear here.'),
    TextButton(
      onPressed: busy ? null : () => run(refresh),
      child: const Text('Refresh ride status'),
    ),
    ...rides.map(rideCard),
  ];

  Widget vehicleOption(String value, String label, IconData icon) {
    final bookable = value != 'bike';
    final price = roadQuote?.fares[value];
    final selected = vehicleCategory == value;
    return Card(
      margin: const EdgeInsets.only(bottom: 7),
      child: ListTile(
        leading: Icon(icon),
        title: Text(label),
        subtitle: bookable ? null : const Text('Not available for booking'),
        trailing: price == null
            ? null
            : Text(
                formatFare(price),
                style: const TextStyle(fontWeight: FontWeight.w700),
              ),
        selected: selected,
        selectedTileColor: Theme.of(context).colorScheme.primaryContainer,
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
        enabled: bookable,
        onTap: !bookable || busy
            ? null
            : () => setState(() => vehicleCategory = value),
      ),
    );
  }

  Widget rideCard(Map<String, dynamic> ride) {
    final driver = ride['driver'] as Map<String, dynamic>?;
    final location = ride['driver_location'] as Map<String, dynamic>?;
    final eta = ride['driver_eta_minutes'];
    return Card(
      child: ListTile(
        title: Text('#${ride['id']} · ${ride['status']}'),
        subtitle: Text(
          '${ride['pickup']} → ${ride['dropoff']}\n${ride['vehicle_category'] ?? 'auto'} · Demo estimate ₹${ride['estimated_fare_rupees']} · payment ${ride['payment_status'] ?? 'disabled'}${driver == null ? '\nMatching nearby drivers…' : '\nDriver: ${driver['display_name']} · ${driver['vehicle_number'] ?? 'vehicle pending'}'}${eta == null ? '' : '\nEstimated ETA: $eta min'}${location == null ? '' : '\nLocation updated: ${location['captured_at']}'}',
        ),
        isThreeLine: true,
        trailing:
            ride['status'] == 'completed' && ride['customer_rating'] == null
            ? PopupMenuButton<int>(
                tooltip: 'Rate ride',
                onSelected: (rating) => run(() async {
                  await api!.rate(ride['id'] as int, rating);
                  await refresh();
                }),
                itemBuilder: (_) => [1, 2, 3, 4, 5]
                    .map(
                      (value) => PopupMenuItem(
                        value: value,
                        child: Text('$value stars'),
                      ),
                    )
                    .toList(),
                icon: const Icon(Icons.star_outline),
              )
            : ride['status'] == 'no_driver_available'
            ? TextButton(
                onPressed: busy
                    ? null
                    : () => run(() async {
                        await api!.rematch(ride['id'] as int);
                        await refresh();
                      }),
                child: const Text('Retry'),
              )
            : ['requested', 'matching', 'accepted'].contains(ride['status'])
            ? TextButton(
                onPressed: busy ? null : () => cancel(ride['id'] as int),
                child: const Text('Cancel'),
              )
            : null,
      ),
    );
  }
}
