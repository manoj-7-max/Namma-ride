import 'dart:async';
import 'dart:convert';

import 'package:geolocator/geolocator.dart';
import 'package:http/http.dart' as http;
import 'package:material_ui/material_ui.dart';
import 'package:url_launcher/url_launcher.dart';

import 'api.dart';
import 'google_identity.dart';
import 'premium_welcome.dart';
import 'session_vault.dart';

void main() => runApp(const NammaRideDriverApp());

class NammaRideDriverApp extends StatelessWidget {
  const NammaRideDriverApp({super.key, this.client});
  final http.Client? client;
  @override
  Widget build(BuildContext context) => MaterialApp(
    title: 'Namma Ride Driver',
    debugShowCheckedModeBanner: false,
    theme: ThemeData(
      colorSchemeSeed: const Color(0xFF1D3C62),
      useMaterial3: true,
      inputDecorationTheme: const InputDecorationTheme(
        border: UnderlineInputBorder(),
        filled: true,
        fillColor: Color(0x00000000),
        contentPadding: EdgeInsets.symmetric(vertical: 16, horizontal: 8),
      ),
    ),
    home: DriverHome(client: client),
  );
}

class DriverHome extends StatefulWidget {
  const DriverHome({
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
  State<DriverHome> createState() => _DriverHomeState();
}

class _DriverHomeState extends State<DriverHome> with WidgetsBindingObserver {
  late final server = TextEditingController(text: widget.serverBase);
  final phone = TextEditingController();
  final contactPhone = TextEditingController();
  final name = TextEditingController();
  final vehicle = TextEditingController();
  final otp = TextEditingController();
  late final http.Client httpClient = widget.client ?? http.Client();
  DriverApi? api;
  int? challengeId;
  bool approved = false;
  bool busy = false;
  bool showEmailStep = false;
  bool signingUp = false;
  bool restoringSession = false;
  bool restoreUnavailable = false;
  bool emailOtpSession = false;
  bool googleLinked = false;
  String? driverName;
  String message = 'Register or sign in. Admin approval is required for rides.';
  List<Map<String, dynamic>> requests = [];
  List<Map<String, dynamic>> rides = [];
  bool online = false;
  bool serverAvailable = false;
  Timer? locationTimer;
  DateTime? lastLocationAt;
  StreamSubscription<Map<String, dynamic>>? liveEvents;
  Timer? reconnectTimer;
  int? watchedRideId;
  int lastEventId = 0;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    if (supportsSecureSession) unawaited(restoreSession());
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (online && state != AppLifecycleState.resumed) {
      setOnline(false);
    }
  }

  @override
  void dispose() {
    contactPhone.dispose();
    WidgetsBinding.instance.removeObserver(this);
    for (final controller in [server, phone, name, vehicle, otp]) {
      controller.dispose();
    }
    if (widget.client == null) {
      httpClient.close();
    }
    locationTimer?.cancel();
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
      final candidate = DriverApi(
        widget.serverBase,
        httpClient,
        emailSignIn: true,
      );
      if (stored['server'] != candidate.base ||
          token == null ||
          token.isEmpty ||
          cachedUser?['role'] != 'driver') {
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
      if (user['role'] != 'driver' ||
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
    locationTimer?.cancel();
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
      requests = [];
      approved = false;
      online = false;
      serverAvailable = false;
      lastLocationAt = null;
      name.clear();
      phone.clear();
      contactPhone.clear();
      otp.clear();
      vehicle.clear();
      message = cleared ? 'Signed out.' : 'Signed out here, but secure storage could not be cleared. Retry below.';
      if (cleared && !revoked) {
        message = 'Signed out here. Server logout could not be confirmed.';
      }
      restoreUnavailable = !cleared;
    });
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
    api = DriverApi(server.text, httpClient, emailSignIn: true);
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
    final uri = Uri.tryParse(server.text.trim());
    if (uri == null || uri.host.isEmpty) {
      setState(() => message = 'The API URL is not configured correctly.');
      return;
    }
    if (phone.text.isEmpty || name.text.isEmpty || vehicle.text.isEmpty) {
      setState(
        () => message = widget.emailSignIn
            ? 'Email, name and vehicle number are required.'
            : 'Phone, name and vehicle number are required.',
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
    api = DriverApi(server.text, httpClient, emailSignIn: widget.emailSignIn);
    final result = await api!.requestOtp(
      phone.text.trim(),
      name.text.trim(),
      vehicle.text.trim(),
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
        challengeId!,
        phone.text.trim(),
        otp.text,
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
        message = 'No account yet. Add your driver details to create one.';
      });
    }
  });

  Future<void> signInWithGoogle() => run(() async {
    final idToken = await requestGoogleIdToken(server.text);
    if (idToken == null || !mounted) return;
    api = DriverApi(server.text, httpClient, emailSignIn: widget.emailSignIn);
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
    if (persist && supportsSecureSession && user['role'] == 'driver') {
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
      driverName = user['display_name'] as String;
      approved = user['driver_approved'] as bool;
      message = approved
          ? 'Signed in and approved.'
          : 'Signed in. Waiting for admin approval.';
    });
    if (approved) await refresh();
    if (storageIssue && mounted) {
      setState(
        () => message = 'Signed in. This device could not save the session.',
      );
    }
  }

  Future<void> refresh() async {
    try {
      final available = await api!.requests();
      final assigned = await api!.rides();
      if (mounted) {
        setState(() {
          requests = available;
          rides = assigned;
          approved = true;
          message = 'Ride lists refreshed.';
        });
        startLiveUpdates(assigned);
      }
    } on ApiException catch (error) {
      if (error.message.contains('approval')) {
        setState(() {
          approved = false;
          message = 'Waiting for admin approval.';
        });
        return;
      }
      rethrow;
    }
  }

  Future<void> accept(int id) => run(() async {
    await api!.accept(id);
    await refresh();
  });
  Future<void> reject(int id) => run(() async {
    await api!.reject(id);
    await refresh();
  });
  Future<void> advance(int id, String state) => run(() async {
    await api!.status(id, state);
    await refresh();
  });

  Future<void> setOnline(bool value) => run(() async {
    if (!value) {
      locationTimer?.cancel();
      locationTimer = null;
      if (lastLocationAt != null) await sendLocation(false);
      setState(() {
        online = false;
        serverAvailable = false;
        message = 'Offline · location sharing stopped.';
      });
      return;
    }
    if (!await Geolocator.isLocationServiceEnabled()) {
      setState(() => message = 'GPS is off. Enable it before going online.');
      return;
    }
    var permission = await Geolocator.checkPermission();
    if (permission == LocationPermission.denied) {
      permission = await Geolocator.requestPermission();
    }
    if (permission == LocationPermission.denied ||
        permission == LocationPermission.deniedForever) {
      setState(() => message = 'Foreground location permission is required.');
      return;
    }
    await sendLocation(true);
    setState(() => online = true);
    locationTimer?.cancel();
    locationTimer = Timer.periodic(const Duration(seconds: 15), (_) async {
      if (!online || !mounted) return;
      try {
        await sendLocation(true);
        await refresh();
      } catch (_) {
        if (mounted) {
          setState(() {
            serverAvailable = false;
            message = 'Availability not confirmed · retrying location sync…';
          });
        }
      }
    });
  });

  Future<void> sendLocation(bool available) async {
    final position = await Geolocator.getCurrentPosition(
      locationSettings: const LocationSettings(
        accuracy: LocationAccuracy.high,
        timeLimit: Duration(seconds: 10),
      ),
    );
    final result = await api!.updateLocation(
      latitude: position.latitude,
      longitude: position.longitude,
      accuracy: position.accuracy,
      available: available,
    );
    if (mounted) {
      setState(() {
        lastLocationAt = DateTime.now();
        serverAvailable = available && result['available'] == true;
        if (available && !serverAvailable) requests = [];
      });
    }
  }

  void startLiveUpdates(List<Map<String, dynamic>> assigned) {
    Map<String, dynamic>? active;
    for (final ride in assigned) {
      if (['accepted', 'arrived', 'started'].contains(ride['status'])) {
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

  Future<void> navigate(Map<String, dynamic> ride) async {
    final lat = ride['pickup_latitude'];
    final lon = ride['pickup_longitude'];
    if (lat == null || lon == null) {
      setState(() => message = 'Pickup coordinates are unavailable.');
      return;
    }
    final uri = Uri.parse('geo:$lat,$lon?q=$lat,$lon');
    if (!await launchUrl(uri, mode: LaunchMode.externalApplication)) {
      setState(() => message = 'No navigation app is available.');
    }
  }

  @override
  Widget build(BuildContext context) {
    if (restoringSession) {
      return const Scaffold(body: Center(child: CircularProgressIndicator()));
    }
    if (!loggedIn && widget.emailSignIn) {
      return PremiumWelcome(
        isDriver: true,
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
      title: const Text('Namma Ride · Driver'),
      actions: [
        if (loggedIn)
          IconButton(
            tooltip: 'Log out',
            onPressed: busy ? null : signOut,
            icon: const Icon(Icons.logout),
          ),
      ],
    ),
    body: SafeArea(
      child: ListView(
        keyboardDismissBehavior: ScrollViewKeyboardDismissBehavior.onDrag,
        padding: const EdgeInsets.all(16),
        children: [
          if (!widget.emailSignIn)
            const Chip(label: Text('PRIVATE TEST · PHASE 3')),
          const Text('Madurantakam, Tamil Nadu · Bike unavailable'),
          const SizedBox(height: 16),
          if (!loggedIn) ...authForm() else ...driverDashboard(),
          const SizedBox(height: 16),
          Semantics(
            liveRegion: true,
            child: Text(message, key: const Key('message')),
          ),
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
          signingUp ? 'Create a driver account' : 'Welcome back, driver',
          style: const TextStyle(fontSize: 22, fontWeight: FontWeight.w700),
        ),
        const SizedBox(height: 4),
        Text(
          !signingUp
              ? 'Enter your email to receive a six-digit code.'
              : (showEmailStep
                    ? 'Step 2 of 2 · Your profile and vehicle'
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
          decoration: const InputDecoration(labelText: 'Driver name'),
        ),
        const SizedBox(height: 10),
        TextField(
          controller: vehicle,
          enabled: !busy,
          textCapitalization: TextCapitalization.characters,
          decoration: const InputDecoration(labelText: 'Vehicle number'),
        ),
        if (widget.emailSignIn) ...[
          const SizedBox(height: 8),
          const Text('Admin approval is required before you can accept rides.'),
        ],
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

  List<Widget> driverDashboard() => [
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
      'Vanakkam, $driverName!',
      style: Theme.of(context).textTheme.headlineSmall,
    ),
    const SizedBox(height: 8),
    Card(
      child: ListTile(
        leading: Icon(approved ? Icons.verified_user : Icons.hourglass_top),
        title: Text(
          approved
              ? 'Admin approved · available for demo rides'
              : 'Approval pending · ride requests are locked',
        ),
      ),
    ),
    FilledButton(
      onPressed: busy ? null : () => run(refresh),
      child: Text(approved ? 'Refresh rides' : 'Check approval'),
    ),
    if (approved) ...[
      SwitchListTile(
        title: Text(
          !online
              ? 'Offline'
              : serverAvailable
              ? 'Online for ride offers'
              : 'Location sharing · availability not confirmed',
        ),
        subtitle: Text(
          lastLocationAt == null
              ? 'Location is not being shared'
              : 'Last update: $lastLocationAt · foreground only',
        ),
        value: online,
        onChanged: busy ? null : setOnline,
      ),
      const Text(
        'Location sharing runs only while this app is open and online. No hidden background tracking.',
      ),
      const SizedBox(height: 20),
      Text('Available requests', style: Theme.of(context).textTheme.titleLarge),
      if (requests.isEmpty)
        Card(
          child: ListTile(
            leading: const Icon(Icons.inbox_outlined),
            title: const Text('No open requests.'),
            subtitle: Text(
              !online
                  ? 'Go online to receive nearby rides.'
                  : serverAvailable
                  ? 'Waiting for nearby rides.'
                  : 'No offers until the server confirms availability.',
            ),
          ),
        ),
      ...requests.map(requestCard),
      const SizedBox(height: 20),
      Text('My rides', style: Theme.of(context).textTheme.titleLarge),
      ...rides.map(assignedCard),
    ],
  ];

  Widget requestCard(Map<String, dynamic> ride) => Card(
    child: Padding(
      padding: const EdgeInsets.all(12),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          ListTile(
            contentPadding: EdgeInsets.zero,
            leading: const Icon(Icons.route_outlined),
            title: Text('${ride['pickup']} → ${ride['dropoff']}'),
            subtitle: Text(
              '${ride['vehicle_category'] ?? 'auto'} · Demo estimate ₹${ride['estimated_fare_rupees']}',
            ),
          ),
          Wrap(
            alignment: WrapAlignment.end,
            spacing: 8,
            children: [
              TextButton(
                onPressed: busy ? null : () => reject(ride['id'] as int),
                child: const Text('Reject'),
              ),
              FilledButton(
                onPressed: busy ? null : () => accept(ride['id'] as int),
                child: const Text('Accept'),
              ),
            ],
          ),
        ],
      ),
    ),
  );

  Widget assignedCard(Map<String, dynamic> ride) {
    const next = {
      'accepted': 'arrived',
      'arrived': 'started',
      'started': 'completed',
    };
    final nextState = next[ride['status']];
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            ListTile(
              contentPadding: EdgeInsets.zero,
              leading: const Icon(Icons.directions_car_outlined),
              title: Text('${ride['pickup']} → ${ride['dropoff']}'),
              subtitle: Text(
                '#${ride['id']} · ${ride['status']} · ₹${ride['estimated_fare_rupees']} demo estimate',
              ),
            ),
            Wrap(
              alignment: WrapAlignment.end,
              spacing: 8,
              runSpacing: 8,
              children: [
                OutlinedButton.icon(
                  onPressed: busy ? null : () => navigate(ride),
                  icon: const Icon(Icons.navigation_outlined),
                  label: const Text('Navigate'),
                ),
                if (nextState != null)
                  FilledButton(
                    onPressed: busy
                        ? null
                        : () => advance(ride['id'] as int, nextState),
                    child: Text(switch (nextState) {
                      'arrived' => 'Mark arrived',
                      'started' => 'Start trip',
                      _ => 'Complete trip',
                    }),
                  ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}
