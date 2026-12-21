import 'dart:async';

import 'package:latlong2/latlong.dart';
import 'package:material_ui/material_ui.dart';

String formatFare(double amount) =>
    '₹${amount.toStringAsFixed(amount % 1 == 0 ? 0 : 2)}';

class RoadQuote {
  const RoadQuote(
    this.distanceKm,
    this.fares,
    this.points,
    this.durationMinutes,
  );
  final double distanceKm;
  final Map<String, double> fares;
  final List<LatLng> points;
  final int? durationMinutes;

  factory RoadQuote.fromJson(Map<String, dynamic> json) {
    final distance = (json['distance_km'] as num).toDouble();
    final costs = json['fares'] as Map;
    final fares = <String, double>{
      for (final category in ['auto', 'car'])
        category: (costs[category] as num).toDouble(),
    };
    if (!distance.isFinite ||
        distance <= 0 ||
        fares.values.any((price) => !price.isFinite || price <= 0)) {
      throw const FormatException('Invalid route quote');
    }
    final shape = (json['route'] as List?) ?? const [];
    return RoadQuote(
      distance,
      fares,
      shape
          .map((raw) {
            final point = raw as List;
            return LatLng(
              (point[0] as num).toDouble(),
              (point[1] as num).toDouble(),
            );
          })
          .toList(growable: false),
      (json['duration_minutes'] as num?)?.ceil(),
    );
  }
}

class TripPlace {
  const TripPlace(this.label, this.point);
  final String label;
  final LatLng point;

  factory TripPlace.fromJson(Map<String, dynamic> value) {
    final name = (value['label'] as String).trim();
    final lat = (value['latitude'] as num).toDouble();
    final lon = (value['longitude'] as num).toDouble();
    if (name.length < 3 ||
        !lat.isFinite ||
        !lon.isFinite ||
        lat.abs() > 90 ||
        lon.abs() > 180) {
      throw const FormatException('Invalid location result');
    }
    return TripPlace(
      name.length > 200 ? name.substring(0, 200) : name,
      LatLng(lat, lon),
    );
  }
}

class TripPicker extends StatefulWidget {
  const TripPicker({super.key, required this.title, required this.search});
  final String title;
  final Future<List<Map<String, dynamic>>> Function(String) search;

  @override
  State<TripPicker> createState() => _TripPickerState();
}

class _TripPickerState extends State<TripPicker> {
  Timer? debounce;
  int generation = 0;
  bool searching = false;
  String? hint;
  List<TripPlace> results = [];

  @override
  void dispose() {
    debounce?.cancel();
    super.dispose();
  }

  void queryChanged(String input) {
    debounce?.cancel();
    final query = input.trim();
    final revision = ++generation;
    setState(() {
      results = [];
      hint = null;
      searching = query.length >= 3;
    });
    if (query.length >= 3) {
      debounce = Timer(const Duration(milliseconds: 350), () {
        unawaited(search(query, revision));
      });
    }
  }

  Future<void> search(String query, int revision) async {
    try {
      final found = (await widget.search(query))
          .map(TripPlace.fromJson)
          .toList();
      if (!mounted || revision != generation) return;
      setState(() {
        results = found;
        searching = false;
        hint = found.isEmpty
            ? 'No places found. Try another name or use the map.'
            : null;
      });
    } catch (_) {
      if (!mounted || revision != generation) return;
      setState(() {
        hint = 'Place search is unavailable. You can set a pin on the map.';
        searching = false;
      });
    }
  }

  @override
  Widget build(BuildContext context) => SafeArea(
    child: Padding(
      padding: EdgeInsets.fromLTRB(
        16,
        16,
        16,
        MediaQuery.viewInsetsOf(context).bottom + 8,
      ),
      child: SingleChildScrollView(
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          mainAxisSize: MainAxisSize.min,
          children: [
            Text(
              widget.title,
              style: Theme.of(context).textTheme.headlineSmall,
            ),
            const SizedBox(height: 10),
            TextField(
              key: const Key('trip-place-query'),
              autofocus: true,
              maxLength: 100,
              onChanged: queryChanged,
              textInputAction: TextInputAction.search,
              decoration: const InputDecoration(
                labelText: 'Search for a shop, landmark or address',
                prefixIcon: Icon(Icons.search),
                counterText: '',
              ),
            ),
            if (searching) const LinearProgressIndicator(),
            if (hint != null) Text(hint!),
            ...results.map(
              (place) => ListTile(
                leading: const Icon(Icons.place_outlined),
                title: Text(place.label),
                onTap: () => Navigator.of(context).pop(place),
              ),
            ),
            const SizedBox(height: 8),
            OutlinedButton.icon(
              onPressed: () => Navigator.of(context).pop(),
              icon: const Icon(Icons.map_outlined),
              label: const Text('Set pin on map'),
            ),
          ],
        ),
      ),
    ),
  );
}
