import 'dart:convert';

import 'package:http/http.dart' as http;

const useEmailSignIn = bool.fromEnvironment('EMAIL_SIGN_IN');

typedef PlaceList = List<Map<String, dynamic>>;

class ApiException implements Exception {
  ApiException(this.message, {this.statusCode});
  final String message;
  final int? statusCode;
  @override
  String toString() => message;
}

class CustomerApi {
  CustomerApi(this.baseUrl, this.client, {this.emailSignIn = useEmailSignIn});
  final bool emailSignIn;
  final String baseUrl;
  final http.Client client;
  String? token;

  String get base => baseUrl.trim().replaceFirst(RegExp(r'/+$'), '');

  Future<void> logout() async {
    try {
      await _send('POST', '/api/v1/auth/logout', authenticated: true);
    } finally {
      token = null;
    }
  }

  Future<Map<String, dynamic>> googleLogin(String idToken) async {
    final result = await _send(
      'POST',
      '/api/v1/auth/google/login',
      body: {'id_token': idToken, 'role': 'customer'},
    );
    token = result['access_token'] as String;
    return result as Map<String, dynamic>;
  }

  Future<void> linkGoogle(String idToken) async {
    await _send(
      'POST',
      '/api/v1/auth/google/link',
      authenticated: true,
      body: {'id_token': idToken},
    );
  }

  Future<void> unlinkGoogle() async {
    await _send('POST', '/api/v1/auth/google/unlink', authenticated: true);
  }

  Future<Map<String, dynamic>> requestReturningCode(String email) async {
    final result = await _send(
      'POST',
      '/api/v1/auth/email/sign-in/request',
      body: {'email': email, 'role': 'customer'},
    );
    return result as Map<String, dynamic>;
  }

  Future<Map<String, dynamic>> readSession() async {
    final result = await _send(
      'GET',
      '/api/v1/auth/session',
      authenticated: true,
    );
    return result as Map<String, dynamic>;
  }

  Future<Map<String, dynamic>> requestOtp({
    required String phone,
    required String name,
    String? contactPhone,
  }) async => (await _send(
    'POST',
    emailSignIn ? '/api/v1/auth/email/request' : '/api/v1/auth/otp/request',
    body: {
      emailSignIn ? 'email' : 'phone': phone,
      if (emailSignIn && contactPhone != null) 'contact_phone': contactPhone,
      'role': 'customer',
      'display_name': name,
    },
  )) as Map<String, dynamic>;

  Future<Map<String, dynamic>> verifyOtp({
    required int challengeId,
    required String phone,
    required String otp,
  }) async {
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

  Future<Map<String, dynamic>> book({
    required String pickup,
    required String dropoff,
    required double distance,
    required double quotedFare,
    required double pickupLatitude,
    required double pickupLongitude,
    required double dropoffLatitude,
    required double dropoffLongitude,
    required String vehicleCategory,
  }) async => (await _send(
    'POST',
    '/api/v1/rides',
    authenticated: true,
    body: {
      'pickup': pickup,
      'dropoff': dropoff,
      'estimated_distance_km': distance,
      'route_required': true,
      'quoted_fare_rupees': quotedFare,
      'pickup_latitude': pickupLatitude,
      'pickup_longitude': pickupLongitude,
      'dropoff_latitude': dropoffLatitude,
      'dropoff_longitude': dropoffLongitude,
      'vehicle_category': vehicleCategory,
    },
  )) as Map<String, dynamic>;

  Future<Map<String, dynamic>> routeQuote({
    required double pickupLatitude,
    required double pickupLongitude,
    required double dropoffLatitude,
    required double dropoffLongitude,
  }) async => (await _send(
    'POST',
    '/api/v1/rides/route-quote',
    authenticated: true,
    body: {
      'pickup_latitude': pickupLatitude,
      'pickup_longitude': pickupLongitude,
      'dropoff_latitude': dropoffLatitude,
      'dropoff_longitude': dropoffLongitude,
    },
  )) as Map<String, dynamic>;

  Future<PlaceList> searchPlaces(String q, {bool dropoff = false}) async {
    final selection = dropoff ? 'dropoff' : 'pickup';
    final data = await _send(
      'GET',
      Uri(
        path: '/api/v1/places/search',
        queryParameters: {'q': q, 'selection': selection},
      ).toString(),
      authenticated: true,
    );
    return (data['places'] as List).cast<Map<String, dynamic>>();
  }

  Future<Map<String, dynamic>> rate(int id, int rating) async => (await _send(
    'PATCH',
    '/api/v1/rides/$id/rating',
    authenticated: true,
    body: {'rating': rating},
  )) as Map<String, dynamic>;

  Future<List<Map<String, dynamic>>> rides() async =>
      (await _send('GET', '/api/v1/rides/mine', authenticated: true) as List)
          .cast<Map<String, dynamic>>();

  Future<Map<String, dynamic>> cancel(int id) async => (await _send(
    'PATCH',
    '/api/v1/rides/$id/status',
    authenticated: true,
    body: {
      'status': 'cancelled',
      'cancellation_reason': 'Cancelled in Customer app',
    },
  )) as Map<String, dynamic>;

  Future<Map<String, dynamic>> rematch(int id) async =>
      (await _send('POST', '/api/v1/rides/$id/rematch', authenticated: true))
          as Map<String, dynamic>;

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
    bool authenticated = false,
  }) async {
    final headers = <String, String>{'Content-Type': 'application/json'};
    if (authenticated) headers['Authorization'] = 'Bearer $token';
    final request = http.Request(method, Uri.parse('$base$path'))
      ..headers.addAll(headers);
    if (body != null) request.body = jsonEncode(body);
    final streamed = await client
        .send(request)
        .timeout(const Duration(seconds: 10));
    final response = await http.Response.fromStream(streamed);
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
