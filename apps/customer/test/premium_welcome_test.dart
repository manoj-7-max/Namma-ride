import 'package:namma_ride_customer/premium_welcome.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';

void main() {
  testWidgets('welcome keeps sign-in fields reachable above a keyboard', (
    tester,
  ) async {
    tester.view.devicePixelRatio = 1;
    tester.view.physicalSize = const Size(360, 640);
    addTearDown(tester.view.resetDevicePixelRatio);
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetViewInsets);

    await tester.pumpWidget(
      const MaterialApp(
        home: PremiumWelcome(
          isDriver: false,
          fields: [
            TextField(decoration: InputDecoration(labelText: 'Email address')),
            SizedBox(height: 36),
            Text('Email me a code'),
          ],
          message: '',
        ),
      ),
    );
    expect(find.text('Namma Ride'), findsOneWidget);
    await tester.enterText(find.byType(TextField), 'test@example.com');
    tester.view.viewInsets = const FakeViewPadding(bottom: 300);
    await tester.pumpAndSettle();
    await tester.ensureVisible(find.text('Email me a code'));
    await tester.pumpAndSettle();
    expect(tester.takeException(), isNull);
    expect(find.text('Email me a code').hitTestable(), findsOneWidget);
  });
}
