import 'package:material_ui/material_ui.dart';

class PremiumWelcome extends StatelessWidget {
  const PremiumWelcome({
    super.key,
    required this.isDriver,
    required this.fields,
    required this.message,
  });

  final bool isDriver;
  final List<Widget> fields;
  final String message;

  @override
  Widget build(BuildContext context) => Scaffold(
    backgroundColor: const Color(0xFF0A1022),
    body: DecoratedBox(
      decoration: const BoxDecoration(
        gradient: LinearGradient(
          begin: Alignment.topLeft,
          end: Alignment.bottomRight,
          colors: [Color(0xFF0A1022), Color(0xFF242846)],
        ),
      ),
      child: SafeArea(
        child: ListView(
          keyboardDismissBehavior: ScrollViewKeyboardDismissBehavior.onDrag,
          padding: const EdgeInsets.fromLTRB(20, 22, 20, 28),
          children: [
            Center(
              child: ConstrainedBox(
                constraints: const BoxConstraints(maxWidth: 480),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    Row(
                      children: [
                        Container(
                          padding: const EdgeInsets.all(8),
                          decoration: BoxDecoration(
                            color: const Color(0xFFF0CE93),
                            borderRadius: BorderRadius.circular(12),
                          ),
                          child: const Icon(
                            Icons.near_me_rounded,
                            color: Color(0xFF17182A),
                          ),
                        ),
                        const SizedBox(width: 12),
                        const Text(
                          'Namma Ride',
                          style: TextStyle(
                            color: Colors.white,
                            fontSize: 20,
                            fontWeight: FontWeight.w800,
                          ),
                        ),
                      ],
                    ),
                    const SizedBox(height: 20),
                    SizedBox(
                      height: 92,
                      child: CustomPaint(painter: _RouteArtwork()),
                    ),
                    const SizedBox(height: 12),
                    Text(
                      isDriver ? 'Your next ride awaits.' : 'Go your way.',
                      style: const TextStyle(
                        color: Colors.white,
                        fontSize: 34,
                        height: 1.02,
                        fontWeight: FontWeight.w800,
                        letterSpacing: -1.4,
                      ),
                    ),
                    const SizedBox(height: 8),
                    const Text(
                      'RIDES MADE SIMPLE',
                      style: TextStyle(
                        color: Color(0xFFF0CE93),
                        fontWeight: FontWeight.w700,
                        letterSpacing: 2,
                        fontSize: 11,
                      ),
                    ),
                    const SizedBox(height: 22),
                    Container(
                      padding: const EdgeInsets.all(20),
                      decoration: BoxDecoration(
                        color: const Color(0xFFF3F0EB),
                        borderRadius: BorderRadius.circular(26),
                      ),
                      child: Theme(
                        data: ThemeData(
                          colorScheme: ColorScheme.fromSeed(
                            seedColor: const Color(0xFF474572),
                          ),
                          inputDecorationTheme: InputDecorationThemeData(
                            filled: true,
                            fillColor: const Color(0xFFE7E4EB),
                            border: OutlineInputBorder(
                              borderSide: BorderSide.none,
                              borderRadius: BorderRadius.circular(15),
                            ),
                          ),
                        ),
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.stretch,
                          children: [
                            Text(
                              isDriver ? 'Sign in to drive' : 'Sign in to ride',
                              style: const TextStyle(
                                color: Color(0xFF25233B),
                                fontSize: 23,
                                fontWeight: FontWeight.w800,
                              ),
                            ),
                            ...fields,
                            if (message.isNotEmpty) ...[
                              const SizedBox(height: 12),
                              Semantics(
                                liveRegion: true,
                                child: Text(message, key: const Key('message')),
                              ),
                            ],
                          ],
                        ),
                      ),
                    ),
                  ],
                ),
              ),
            ),
          ],
        ),
      ),
    ),
  );
}

class _RouteArtwork extends CustomPainter {
  @override
  void paint(Canvas canvas, Size size) {
    final w = size.width;
    final h = size.height;
    final blocks = Paint()..color = const Color(0xFF373C61);
    for (var i = 0; i < 8; i++) {
      final left = w * (.06 + i * .112);
      final top = h * (.20 + (i % 3) * .17);
      canvas.drawRRect(
        RRect.fromRectAndRadius(
          Rect.fromLTWH(left, top, w * .065, h - top),
          const Radius.circular(4),
        ),
        blocks,
      );
    }
    final route = Path()
      ..moveTo(w * .08, h * .73)
      ..cubicTo(w * .35, h * .03, w * .39, h * .98, w * .58, h * .53)
      ..quadraticBezierTo(w * .72, h * .14, w * .92, h * .21);
    final gold = Paint()..color = const Color(0xFFF0CE93);
    canvas.drawPath(
      route,
      Paint()
        ..color = gold.color
        ..style = PaintingStyle.stroke
        ..strokeCap = StrokeCap.round
        ..strokeWidth = 3,
    );
    canvas.drawCircle(Offset(w * .08, h * .73), 5, gold);
    canvas.drawCircle(Offset(w * .92, h * .21), 9, gold);
    canvas.drawCircle(Offset(w * .92, h * .21), 4, blocks);
  }

  @override
  bool shouldRepaint(covariant _RouteArtwork oldDelegate) => false;
}
