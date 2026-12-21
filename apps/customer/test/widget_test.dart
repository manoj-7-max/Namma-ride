import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:namma_ride_customer/main.dart';

void main() {
  testWidgets('shows private Phase 3 customer registration', (tester) async {
    await tester.pumpWidget(const NammaRideCustomerApp());
    expect(find.text('PRIVATE TEST · PHASE 3'), findsOneWidget);
    expect(find.text('Request test OTP'), findsOneWidget);
    expect(find.textContaining('No real payments'), findsOneWidget);
  });

  testWidgets('registers, verifies and books a demo ride', (tester) async {
    await tester.binding.setSurfaceSize(const Size(430, 1100));
    addTearDown(() => tester.binding.setSurfaceSize(null));
    var requests = 0;
    var quoteRequests = 0;
    var expectQuoteFailure = true;
    final client = MockClient((request) async {
      if (request.url.path.endsWith('/otp/request')) {
        requests++;
        return http.Response(
          jsonEncode({'challenge_id': 7, 'expires_in_seconds': 300}),
          200,
        );
      }
      if (request.url.path.endsWith('/otp/verify')) {
        return http.Response(
          jsonEncode({
            'access_token': 'token',
            'token_type': 'bearer',
            'user': {
              'id': 1,
              'display_name': 'Anbu',
              'phone': '+919876543210',
              'role': 'customer',
              'driver_approved': false,
              'vehicle_number': null,
            },
          }),
          200,
        );
      }
      if (request.url.path == '/api/v1/places/search') {
        final pickup = request.url.queryParameters['q'] == 'Bus Stand';
        expect(
          request.url.queryParameters['selection'],
          pickup ? 'pickup' : 'dropoff',
        );
        return http.Response(
          jsonEncode({
            'places': [
              {
                'label': pickup
                    ? 'Madurantakam Bus Stand'
                    : 'Madurantakam Railway Station',
                'latitude': pickup ? 12.508 : 12.515,
                'longitude': pickup ? 79.884 : 79.89,
              },
            ],
          }),
          200,
        );
      }
      if (request.url.path == '/api/v1/rides/route-quote') {
        quoteRequests++;
        final payload = jsonDecode(request.body) as Map;
        expect(payload['pickup_latitude'], 12.508);
        expect(payload['dropoff_longitude'], 79.89);
        expect(payload.containsKey('estimated_distance_km'), isFalse);
        if (expectQuoteFailure) return http.Response('{}', 503);
        return http.Response(
          jsonEncode({
            'distance_km': 3.6,
            'fares': {'auto': 95.0, 'car': 168.0},
            'route': [
              [12.508, 79.884],
              [12.515, 79.89],
            ],
            'duration_minutes': 8,
          }),
          200,
        );
      }
      if (request.url.path == '/api/v1/rides' && request.method == 'POST') {
        final payload = jsonDecode(request.body) as Map;
        expect(payload['route_required'], isTrue);
        expect(payload['estimated_distance_km'], 3.6);
        expect(payload['quoted_fare_rupees'], 95.0);
        expect(payload['vehicle_category'], 'auto');
        return http.Response(
          jsonEncode({
            'id': 3,
            'status': 'requested',
            'estimated_fare_rupees': 95.0,
          }),
          201,
        );
      }
      if (request.url.path.endsWith('/rides/mine')) {
        return http.Response('[]', 200);
      }
      return http.Response('{}', 404);
    });
    await tester.pumpWidget(NammaRideCustomerApp(client: client));
    await tester.enterText(
      find.byType(TextField).at(0),
      'https://pilot.example',
    );
    await tester.enterText(find.byType(TextField).at(1), '9876543210');
    await tester.enterText(find.byType(TextField).at(2), 'Anbu');
    await tester.tap(find.text('Request test OTP'));
    await tester.pumpAndSettle();
    expect(find.textContaining('private-test operator'), findsOneWidget);
    await tester.tap(find.text('Edit details'));
    await tester.pumpAndSettle();
    expect(find.text('Six-digit OTP'), findsNothing);
    await tester.tap(find.text('Request test OTP'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Request new code'));
    await tester.pumpAndSettle();
    expect(requests, 3);
    await tester.enterText(
      find.widgetWithText(TextField, 'Six-digit OTP'),
      '123456',
    );
    expect(find.text('Edit details'), findsOneWidget);
    expect(find.text('Request new code'), findsOneWidget);
    await tester.tap(find.text('Verify and sign in'));
    await tester.pumpAndSettle();
    expect(find.text('Vanakkam, Anbu!'), findsOneWidget);
    expect(find.text('Estimated distance (km)'), findsNothing);
    Future<void> choosePlace(String key, String query, String result) async {
      await tester.tap(find.byKey(Key(key)));
      await tester.pumpAndSettle();
      await tester.enterText(find.byKey(const Key('trip-place-query')), query);
      await tester.pump(const Duration(milliseconds: 450));
      await tester.pumpAndSettle();
      await tester.tap(find.text(result));
      await tester.pumpAndSettle();
    }

    await choosePlace('pickup-place', 'Bus Stand', 'Madurantakam Bus Stand');
    expect(quoteRequests, 0);
    await choosePlace(
      'dropoff-place',
      'Railway Station',
      'Madurantakam Railway Station',
    );
    expect(quoteRequests, 1);
    expect(
      tester
          .widget<FilledButton>(
            find.widgetWithText(FilledButton, 'Request demo ride'),
          )
          .onPressed,
      isNull,
    );
    expectQuoteFailure = false;
    await tester.ensureVisible(find.text('Retry fare'));
    await tester.tap(find.text('Retry fare'));
    await tester.pumpAndSettle();
    expect(quoteRequests, 2);
    expect(find.textContaining('3.6 km by road'), findsOneWidget);
    await tester.ensureVisible(find.text('Bike'));
    final bike = find.widgetWithText(ListTile, 'Bike');
    expect(tester.widget<ListTile>(bike).enabled, isFalse);
    await tester.tap(find.text('Request Auto · ₹95'));
    await tester.pumpAndSettle();
    expect(find.textContaining('Estimated fare ₹95'), findsOneWidget);
  });
}
