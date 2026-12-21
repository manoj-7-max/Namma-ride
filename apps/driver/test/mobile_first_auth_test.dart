import 'dart:convert';

import 'package:namma_ride_driver/main.dart';
import 'package:namma_ride_driver/session_vault.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:material_ui/material_ui.dart';

class EmptyVault implements SessionVault {
  const EmptyVault();

  @override
  Future<String?> read() async => null;

  @override
  Future<void> write(String value) async {}

  @override
  Future<void> clear() async {}
}

void main() {
  testWidgets('mobile first, then email, then an email-only OTP request', (
    tester,
  ) async {
    tester.view.devicePixelRatio = 1;
    tester.view.physicalSize = const Size(360, 800);
    addTearDown(tester.view.resetDevicePixelRatio);
    addTearDown(tester.view.resetPhysicalSize);

    final requests = <http.Request>[];
    final client = MockClient((request) async {
      requests.add(request);
      return http.Response('{"challenge_id":4}', 200);
    });
    await tester.pumpWidget(
      MaterialApp(
        home: DriverHome(
          client: client,
          emailSignIn: true,
          sessionVault: const EmptyVault(),
          serverBase: 'https://example.invalid',
        ),
      ),
    );
    await tester.pumpAndSettle();
    expect(find.text('Mobile number'), findsNothing);
    await tester.ensureVisible(find.text('Create an account'));
    await tester.tap(find.text('Create an account'));
    await tester.pumpAndSettle();
    expect(find.text('Mobile number'), findsOneWidget);
    expect(find.text('Email address'), findsNothing);
    await tester.tap(find.text('Continue'));
    await tester.pumpAndSettle();
    expect(
      find.text('Enter a valid mobile number to continue.'),
      findsOneWidget,
    );
    await tester.enterText(find.byType(TextField).first, '9876543210');
    await tester.tap(find.text('Continue'));
    await tester.pumpAndSettle();
    expect(find.text('Email address'), findsOneWidget);
    await tester.enterText(find.byType(TextField).first, 'test@example.com');
    await tester.enterText(find.byType(TextField).at(1), 'Sample Person');
    await tester.enterText(find.byType(TextField).at(2), 'TN19AB1234');
    await tester.pumpAndSettle();
    await tester.ensureVisible(find.text('Email me a code'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Email me a code'));
    await tester.pumpAndSettle();

    expect(requests.single.url.path, '/api/v1/auth/email/request');
    final body = jsonDecode(requests.single.body) as Map<String, dynamic>;
    expect(body['email'], 'test@example.com');
    expect(body['contact_phone'], '9876543210');
    expect(body.containsKey('phone'), isFalse);
    expect(find.text('Code requested for test@example.com'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });
}
