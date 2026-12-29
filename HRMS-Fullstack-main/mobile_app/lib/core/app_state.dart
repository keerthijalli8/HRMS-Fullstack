import 'package:flutter/foundation.dart';

import 'services.dart';

/// Bumped after any change the app saves (check-in, leave, approval…), so open screens reload
/// from the server. Everything shown comes from the backend; nothing is kept as local sample data.
final ValueNotifier<int> dataVersion = ValueNotifier<int>(0);
void notifyDataChanged() => dataVersion.value++;

/// Last GPS reading taken for attendance (shown on the attendance screen).
final ValueNotifier<LocationSnapshot?> latestLocationSnapshot = ValueNotifier<LocationSnapshot?>(null);

Map<String, dynamic> locationPayload(LocationSnapshot snap) => {
      'latitude': snap.lat,
      'longitude': snap.lng,
      'accuracy': snap.accuracy.isFinite ? snap.accuracy.round() : null,
      'label': snap.distance.isFinite ? snap.nearestLocationName : 'Mobile app (GPS)',
      'distanceMeters': snap.distance.isFinite ? snap.distance.round() : null,
      'inGeofence': snap.inside && snap.distance.isFinite,
      'capturedAt': snap.capturedAt.toUtc().toIso8601String(),
      'source': 'device_gps',
      'shared': true,
    };
