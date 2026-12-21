import 'dart:convert';

import 'package:namma_ride_customer/main.dart';
import 'package:namma_ride_customer/session_vault.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:material_ui/material_ui.dart';

class MemoryVault implements SessionVault {
  String? value;
  @override
  Future<String?> read() async => value;
  @override
  Future<void> write(String value) async {
    this.value = value;
  }

  @override
  Future<void> clear() async {
    value = null;
  }
}

void main() {
  testWidgets('returning sign-in, cold restart, and logout', (tester) async {
    final vault = MemoryVault();
    final requests = <http.Request>[];
    var invalid = false;
    const user = {
      'role': 'customer',
      'display_name': 'Returning Tester',
      'driver_approved': false,
      'is_active': true,
    };
    final client = MockClient((request) async {
      requests.add(request);
      switch (request.url.path) {
        case '/api/v1/auth/email/sign-in/request':
          final data = jsonDecode(request.body) as Map;
          expect(data['email'], 'returning@example.com');
          expect(data.containsKey('display_name'), isFalse);
          expect(data.containsKey('vehicle_number'), isFalse);
          return http.Response('{"challenge_id":5}', 200);
        case '/api/v1/auth/email/verify':
          final data = jsonDecode(request.body) as Map;
          if (data['otp'] != '123456') {
            return http.Response('{"detail":"Invalid or expired code"}', 400);
          }
          return http.Response(
            jsonEncode({'access_token': 'test-token', 'user': user}),
            200,
          );
        case '/api/v1/auth/logout':
          expect(request.method, 'POST');
          expect(request.headers['authorization'], 'Bearer test-token');
          return http.Response('', 204);
        case '/api/v1/auth/session':
          expect(request.headers['authorization'], 'Bearer test-token');
          return invalid
              ? http.Response('{"detail":"Invalid or expired token"}', 401)
              : http.Response(jsonEncode(user), 200);
        case '/api/v1/rides/mine':
          return http.Response('[]', 200);
        default:
          throw StateError('Unexpected request: ${request.url.path}');
      }
    });
    Widget freshApp() => MaterialApp(
      home: CustomerHome(
        client: client,
        emailSignIn: true,
        serverBase: 'https://example.invalid',
        sessionVault: vault,
      ),
    );
    Future<void> press(String label) async {
      await tester.ensureVisible(find.text(label));
      await tester.tap(find.text(label));
      await tester.pumpAndSettle();
    }

    await tester.pumpWidget(freshApp());
    await tester.pumpAndSettle();
    expect(find.text('Mobile number'), findsOneWidget);
    await tester.enterText(find.byType(TextField).first, '9876543210');
    await press('Continue');
    await tester.enterText(
      find.byType(TextField).at(1),
      'returning@example.com',
    );
    await press('Email me a sign-in code');
    await tester.enterText(find.byType(TextField).first, '654321');
    await press('Verify and sign in');
    expect(find.text('Invalid or expired code'), findsOneWidget);
    await press('Edit details');
    await press('Email me a sign-in code');
    await press('Request new code');
    await tester.enterText(find.byType(TextField).first, '123456');
    await press('Verify and sign in');
    expect(vault.value, contains('test-token'));
    expect(find.byTooltip('Log out'), findsOneWidget);
    expect(
      requests
          .where(
            (request) =>
                request.url.path == '/api/v1/auth/email/sign-in/request',
          )
          .length,
      3,
    );

    final saved = vault.value;
    await tester.pumpWidget(const SizedBox());
    await tester.pumpWidget(freshApp());
    await tester.pumpAndSettle();
    expect(find.byTooltip('Log out'), findsOneWidget);
    expect(
      requests.any((request) => request.url.path == '/api/v1/auth/session'),
      isTrue,
    );
    await tester.tap(find.byTooltip('Log out'));
    await tester.pumpAndSettle();
    expect(vault.value, isNull);
    expect(
      requests.any((request) => request.url.path == '/api/v1/auth/logout'),
      isTrue,
    );
    expect(find.text('Mobile number'), findsOneWidget);

    vault.value = saved;
    invalid = true;
    await tester.pumpWidget(const SizedBox());
    await tester.pumpWidget(freshApp());
    await tester.pumpAndSettle();
    expect(vault.value, isNull);
    expect(find.byTooltip('Log out'), findsNothing);
    expect(find.text('Mobile number'), findsOneWidget);
    await tester.pumpWidget(const SizedBox());
  });
}
