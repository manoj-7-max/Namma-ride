import 'package:flutter/foundation.dart';
import 'package:google_sign_in/google_sign_in.dart';

import 'api.dart';

const _googleServerClientId = String.fromEnvironment('GOOGLE_SERVER_CLIENT_ID');
Future<void>? _initialization;

bool get googleSignInAvailable =>
    !kIsWeb &&
    defaultTargetPlatform == TargetPlatform.android &&
    _googleServerClientId.isNotEmpty;

Future<String?> requestGoogleIdToken(String server) async {
  final endpoint = Uri.tryParse(server.trim());
  if (!googleSignInAvailable ||
      endpoint == null ||
      endpoint.scheme != 'https' ||
      endpoint.host.isEmpty) {
    throw ApiException('Google sign-in requires a configured HTTPS server.');
  }
  final google = GoogleSignIn.instance;
  try {
    await (_initialization ??= google.initialize(
      serverClientId: _googleServerClientId,
    ));
    await google.signOut();
    final account = await google.authenticate();
    final token = account.authentication.idToken;
    if (token == null) {
      throw ApiException('Google returned no identity token. Try email OTP.');
    }
    return token;
  } on GoogleSignInException catch (error) {
    if (error.code == GoogleSignInExceptionCode.canceled) return null;
    throw ApiException('Google sign-in unavailable. Try email OTP.');
  }
}
