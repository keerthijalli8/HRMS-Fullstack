import 'dart:async';
import 'dart:math';
import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';
import 'package:geolocator/geolocator.dart';
import 'app_config.dart';
import 'hrms_api.dart';

class AppServices {
  static final location = LocationService();

  /// Loads the company's work locations (with coordinates) from the backend.
  static Future<void> init() async {}
}

class WorkLocation {
  final String name;
  final String address;
  final double latitude;
  final double longitude;
  const WorkLocation(
      {required this.name,
      required this.address,
      required this.latitude,
      required this.longitude});
}

class LocationSnapshot {
  final double lat, lng, accuracy, distance;
  final bool inside, isFresh;
  final DateTime capturedAt;
  final String nearestLocationName;
  final LocationFailure? retryFailure;
  const LocationSnapshot({
    required this.lat,
    required this.lng,
    required this.accuracy,
    required this.distance,
    required this.inside,
    required this.isFresh,
    required this.capturedAt,
    required this.nearestLocationName,
    this.retryFailure,
  });

  bool get accuracyAcceptable =>
      accuracy.isFinite &&
      accuracy >= 0 &&
      accuracy <= AppConfig.maximumLocationAccuracyMeters;

  bool get coordinatesValid =>
      lat.isFinite &&
      lng.isFinite &&
      lat >= -90 &&
      lat <= 90 &&
      lng >= -180 &&
      lng <= 180;

  bool get verified =>
      isFresh && coordinatesValid && accuracyAcceptable && inside;

  String get verificationStatus {
    final status = !isFresh
        ? 'Unverified: location reading is stale'
        : !coordinatesValid
            ? 'Unverified: GPS coordinates are invalid'
            : !accuracyAcceptable
                ? 'Unverified: GPS accuracy exceeds '
                    '${AppConfig.maximumLocationAccuracyMeters}m'
                : !inside
                    ? 'Outside the ${AppConfig.geofenceRadiusMeters}m office area'
                    : !distance.isFinite
                        ? 'Location recorded (no office area set by HR)'
                        : 'Verified within the office area';
    if (retryFailure == null) return status;
    return '$status · retry failed: '
        '${LocationException(retryFailure!).message}';
  }

  LocationSnapshot withRetryFailure(LocationFailure failure) =>
      LocationSnapshot(
        lat: lat,
        lng: lng,
        accuracy: accuracy,
        distance: distance,
        inside: inside,
        isFresh: isFresh,
        capturedAt: capturedAt,
        nearestLocationName: nearestLocationName,
        retryFailure: failure,
      );
}

enum LocationFailure {
  permissionDenied,
  permissionDeniedForever,
  servicesDisabled,
  timeout,
  unavailable,
}

class LocationException implements Exception {
  final LocationFailure failure;
  const LocationException(this.failure);

  String get message => switch (failure) {
        LocationFailure.permissionDenied =>
          'Location permission was denied. Allow location access in browser or device settings, then retry.',
        LocationFailure.permissionDeniedForever =>
          'Location permission is blocked. Enable location access for this app or site in settings, then retry.',
        LocationFailure.servicesDisabled =>
          'Location services are turned off. Enable GPS/location services, then retry.',
        LocationFailure.timeout =>
          'Timed out while requesting your current location. Check GPS and retry.',
        LocationFailure.unavailable =>
          'Your current location is unavailable. Check location access and retry.',
      };
}

class LocationService {
  /// Work locations set by HR in the dashboard (Organization > Locations). Only locations with
  /// coordinates take part in the geofence.
  List<WorkLocation> authorisedLocations = const [];
  bool loaded = false;

  /// True when HR has set coordinates for at least one location.
  bool get geofenceConfigured => authorisedLocations.isNotEmpty;

  Future<void> loadWorkLocations() async {
    final rows = await HrmsApi.list('/v1/organization/locations');
    authorisedLocations = [
      for (final r in rows)
        if (r['latitude'] != null && r['longitude'] != null && s(r['status'], 'Active').toLowerCase() != 'inactive')
          WorkLocation(
            name: s(r['name'], 'Office'),
            address: [s(r['address']), s(r['city'])].where((e) => e.isNotEmpty).join(', '),
            latitude: n(r['latitude']),
            longitude: n(r['longitude']),
          ),
    ];
    loaded = true;
  }

  Future<LocationSnapshot> getCurrentLocation() async {
    try {
      var permission = await Geolocator.checkPermission();
      if (permission == LocationPermission.deniedForever) {
        throw const LocationException(LocationFailure.permissionDeniedForever);
      }

      // On web, getCurrentPosition itself triggers the browser permission prompt.
      // Its bounded request avoids the plugin's unbounded permission-request read.
      if (!kIsWeb &&
          (permission == LocationPermission.denied ||
              permission == LocationPermission.unableToDetermine)) {
        permission = await Geolocator.requestPermission();
      }
      if (!kIsWeb &&
          (permission == LocationPermission.denied ||
              permission == LocationPermission.deniedForever ||
              permission == LocationPermission.unableToDetermine)) {
        throw LocationException(
          permission == LocationPermission.deniedForever
              ? LocationFailure.permissionDeniedForever
              : LocationFailure.permissionDenied,
        );
      }

      if (!await Geolocator.isLocationServiceEnabled()) {
        throw const LocationException(LocationFailure.servicesDisabled);
      }

      LocationSnapshot? latest;
      for (var reading = 0;
          reading < AppConfig.locationAccuracyReadings;
          reading++) {
        final settings = kIsWeb
            ? WebSettings(
                accuracy: LocationAccuracy.high,
                maximumAge: Duration.zero,
                timeLimit: AppConfig.locationRequestTimeout,
              )
            : const LocationSettings(
                accuracy: LocationAccuracy.high,
                timeLimit: AppConfig.locationRequestTimeout,
              );
        final requestedAt = DateTime.now();
        late final Position position;
        try {
          // Our own time limit as well: some browsers and the web plugin never answer.
          position = await Geolocator.getCurrentPosition(locationSettings: settings)
              .timeout(AppConfig.locationRequestTimeout);
        } on TimeoutException {
          if (latest != null) {
            return latest.withRetryFailure(LocationFailure.timeout);
          }
          rethrow;
        } on LocationServiceDisabledException {
          if (latest != null) {
            return latest.withRetryFailure(LocationFailure.servicesDisabled);
          }
          rethrow;
        } on PermissionDeniedException {
          if (latest != null) {
            return latest.withRetryFailure(LocationFailure.permissionDenied);
          }
          rethrow;
        } on PositionUpdateException {
          if (latest != null) {
            return latest.withRetryFailure(LocationFailure.unavailable);
          }
          rethrow;
        } on PlatformException {
          if (latest != null) {
            return latest.withRetryFailure(LocationFailure.unavailable);
          }
          rethrow;
        }
        latest = evaluatePosition(position, requestedAt: requestedAt);
        if (latest.isFresh &&
            latest.coordinatesValid &&
            latest.accuracyAcceptable) {
          return latest;
        }
      }
      return latest!;
    } on LocationException {
      rethrow;
    } on TimeoutException {
      throw const LocationException(LocationFailure.timeout);
    } on LocationServiceDisabledException {
      throw const LocationException(LocationFailure.servicesDisabled);
    } on PermissionDeniedException {
      throw const LocationException(LocationFailure.permissionDenied);
    } on PositionUpdateException {
      throw const LocationException(LocationFailure.unavailable);
    } on PlatformException {
      throw const LocationException(LocationFailure.unavailable);
    }
  }

  LocationSnapshot evaluatePosition(Position p, {DateTime? requestedAt}) {
    final age = DateTime.now().difference(p.timestamp);
    return evaluateCoordinates(
      p.latitude,
      p.longitude,
      p.accuracy,
      capturedAt: p.timestamp,
      isFresh: age >= Duration.zero &&
          age <= AppConfig.maximumPositionAge &&
          (requestedAt == null ||
              !p.timestamp.isBefore(
                requestedAt.subtract(const Duration(seconds: 2)),
              )),
    );
  }

  LocationSnapshot evaluateCoordinates(
    double lat,
    double lng,
    double accuracy, {
    DateTime? capturedAt,
    bool isFresh = true,
  }) {
    var nearestDistance = double.infinity;
    var nearestName = authorisedLocations.isEmpty ? 'No office location set by HR' : 'authorised work location';
    for (final location in authorisedLocations) {
      final d = distanceMeters(lat, lng, location.latitude, location.longitude);
      if (d < nearestDistance) {
        nearestDistance = d;
        nearestName = location.name;
      }
    }
    return LocationSnapshot(
      lat: lat,
      lng: lng,
      accuracy: accuracy,
      distance: nearestDistance,
      // Without coordinates from HR there is no fence: the position is recorded as is.
      inside: authorisedLocations.isEmpty || nearestDistance <= AppConfig.geofenceRadiusMeters,
      isFresh: isFresh,
      capturedAt: capturedAt ?? DateTime.now(),
      nearestLocationName: nearestName,
    );
  }

  double distanceMeters(double lat1, double lon1, double lat2, double lon2) {
    const r = 6371000.0;
    final dLat = _rad(lat2 - lat1), dLon = _rad(lon2 - lon1);
    final a = sin(dLat / 2) * sin(dLat / 2) +
        cos(_rad(lat1)) * cos(_rad(lat2)) * sin(dLon / 2) * sin(dLon / 2);
    final boundedA = a.clamp(0.0, 1.0);
    return r * 2 * atan2(sqrt(boundedA), sqrt(1 - boundedA));
  }

  double _rad(double d) => d * pi / 180;
}
