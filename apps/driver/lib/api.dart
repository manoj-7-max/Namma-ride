import 'dart:convert';

import 'package:http/http.dart' as http;

const useEmailSignIn = bool.fromEnvironment('EMAIL_SIGN_IN');

class ApiException implements Exception {
  ApiException(this.message, {this.statusCode});
  final String message;
  final int? statusCode;
}

class DriverApi {
  DriverApi(this.baseUrl, this.client, {this.emailSignIn = useEmailSignIn});
  final bool emailSignIn;
  final String baseUrl;
  final http.Client client;
  String? token;
  String get base => baseUrl.trim().replaceFirst(RegExp(r'/+$'), '');

  Future<void> logout() async {
    try {
      await _send('POST', '/api/v1/auth/logout', auth: true);
    } finally {
      token = null;
    }
  }

  Future<Map<String, dynamic>> googleLogin(String idToken) async {
    final result = await _send(
      'POST',
      '/api/v1/auth/google/login',
      body: {'id_token': idToken, 'role': 'driver'},
    );
    token = result['access_token'] as String;
    return result as Map<String, dynamic>;
  }

  Future<void> linkGoogle(String idToken) async {
    await _send(
      'POST',
      '/api/v1/auth/google/link',
      auth: true,
      body: {'id_token': idToken},
    );
  }

  Future<void> unlinkGoogle() async {
    await _send('POST', '/api/v1/auth/google/unlink', auth: true);
  }

  Future<Map<String, dynamic>> requestReturningCode(String email) async {
    final result = await _send(
      'POST',
      '/api/v1/auth/email/sign-in/request',
      body: {'email': email, 'role': 'driver'},
    );
    return result as Map<String, dynamic>;
  }

  Future<Map<String, dynamic>> readSession() async {
    final result = await _send('GET', '/api/v1/auth/session', auth: true);
    return result as Map<String, dynamic>;
  }

  Future<Map<String, dynamic>> requestOtp(
    String phone,
    String name,
    String vehicle, {
    String? contactPhone,
  }) async => (await _send(
    'POST',
    emailSignIn ? '/api/v1/auth/email/request' : '/api/v1/auth/otp/request',
    body: {
      emailSignIn ? 'email' : 'phone': phone,
      if (emailSignIn && contactPhone != null) 'contact_phone': contactPhone,
      'role': 'driver',
      'display_name': name,
      'vehicle_number': vehicle,
    },
  )) as Map<String, dynamic>;
  Future<Map<String, dynamic>> verifyOtp(
    int challengeId,
    String phone,
    String otp,
  ) async {
    final result = await _send(
      'POST',
      emailSignIn ? '/api/v1/auth/email/verify' : '/api/v1/auth/otp/verify',
      body: {
        'challenge_id': challengeId,
        emailSignIn ? 'email' : 'phone': phone,
        'otp': otp,
      },
    );
    token = result['access_token'] as String;
    return result;
  }

  Future<List<Map<String, dynamic>>> requests() async =>
      (await _send('GET', '/api/v1/driver/requests', auth: true) as List)
          .cast<Map<String, dynamic>>();
  Future<List<Map<String, dynamic>>> rides() async =>
      (await _send('GET', '/api/v1/rides/mine', auth: true) as List)
          .cast<Map<String, dynamic>>();
  Future<void> reject(int id) async =>
      _send('POST', '/api/v1/driver/requests/$id/reject', auth: true);
  Future<Map<String, dynamic>> accept(int id) async =>
      (await _send('POST', '/api/v1/driver/requests/$id/accept', auth: true))
          as Map<String, dynamic>;
  Future<Map<String, dynamic>> status(int id, String status) async =>
      (await _send(
        'PATCH',
        '/api/v1/rides/$id/status',
        auth: true,
        body: {'status': status},
      )) as Map<String, dynamic>;

  Future<Map<String, dynamic>> updateLocation({
    required double latitude,
    required double longitude,
    required double accuracy,
    required bool available,
  }) async => (await _send(
    'PUT',
    '/api/v1/driver/location',
    auth: true,
    body: {
      'latitude': latitude,
      'longitude': longitude,
      'accuracy_m': accuracy,
      'captured_at': DateTime.now().toUtc().toIso8601String(),
      'available': available,
    },
  )) as Map<String, dynamic>;

  Stream<Map<String, dynamic>> watchEvents(
    int rideId, {
    int afterId = 0,
  }) async* {
    final request = http.Request(
      'GET',
      Uri.parse('$base/api/v1/rides/$rideId/events/stream?after_id=$afterId'),
    )..headers['Authorization'] = 'Bearer $token';
    final response = await client
        .send(request)
        .timeout(const Duration(seconds: 10));
    if (response.statusCode != 200) {
      throw ApiException('Live updates unavailable (${response.statusCode})');
    }
    await for (final line
        in response.stream
            .transform(utf8.decoder)
            .transform(const LineSplitter())) {
      if (line.startsWith('data: ')) {
        yield (jsonDecode(line.substring(6)) as Map).cast<String, dynamic>();
      }
    }
  }

  Future<dynamic> _send(
    String method,
    String path, {
    Map<String, dynamic>? body,
    bool auth = false,
  }) async {
    final request = http.Request(method, Uri.parse('$base$path'))
      ..headers['Content-Type'] = 'application/json';
    if (auth) request.headers['Authorization'] = 'Bearer $token';
    if (body != null) request.body = jsonEncode(body);
    final response = await http.Response.fromStream(
      await client.send(request).timeout(const Duration(seconds: 10)),
    );
    dynamic decoded;
    try {
      decoded = response.body.isEmpty ? null : jsonDecode(response.body);
    } on FormatException {
      throw ApiException(
        'Unexpected server response (HTTP ${response.statusCode}).',
        statusCode: response.statusCode,
      );
    }
    if (response.statusCode < 200 || response.statusCode >= 300) {
      throw ApiException(
        decoded is Map
            ? decoded['detail']?.toString() ?? 'Request failed'
            : 'Request failed (${response.statusCode})',
        statusCode: response.statusCode,
      );
    }
    return decoded;
  }
}
