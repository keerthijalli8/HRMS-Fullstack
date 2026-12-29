import 'package:flutter_test/flutter_test.dart';
import 'package:technomold_employee/core/services.dart';

void main() {
  group('LocationService', () {
    late LocationService location;
    setUp(() => location = LocationService());

    test('calculates Haversine distance in metres', () {
      expect(location.distanceMeters(0, 0, 0, 0.001), closeTo(111.2, 0.2));
    });

    test('uses office locations from the backend for the 300 m area', () {
      location.authorisedLocations = const [
        WorkLocation(name: 'Head office', address: '', latitude: 0, longitude: 0),
        WorkLocation(name: 'Branch', address: '', latitude: 10, longitude: 10),
      ];
      final inside = location.evaluateCoordinates(0, 0, 10);
      expect(inside.inside, isTrue);
      expect(inside.nearestLocationName, 'Head office');
      final outside = location.evaluateCoordinates(0, 0.01, 10);
      expect(outside.inside, isFalse);
    });

    test('without office coordinates the position is recorded, not blocked', () {
      location.authorisedLocations = const [];
      final snap = location.evaluateCoordinates(17.4, 78.4, 10);
      expect(snap.inside, isTrue);
      expect(location.geofenceConfigured, isFalse);
    });
  });
}
