#!/usr/bin/env python3
"""Small test runner for SensorReader tests without pytest.
Runs two checks: simulation read, and gpsd cache affecting read.
Exits with code 0 on success, non-zero on failure.
"""
import sys
import traceback

from src.sensors import SensorReader

failures = 0

print('TEST 1: simulation read')
try:
    s = SensorReader(use_hardware=False)
    d = s.read()
    assert isinstance(d, dict)
    assert 'lat' in d and 'lon' in d and 'yaw' in d
    assert isinstance(d['lat'], float)
    assert isinstance(d['lon'], float)
    print('  OK')
except Exception:
    failures += 1
    print('  FAIL')
    traceback.print_exc()

print('TEST 2: gpsd cache affects read')
try:
    s = SensorReader(use_hardware=True)
    # avoid invoking gpspipe in tests; force using cache path
    s._use_gpsd = False
    s._gpsd_cache = None
    _ = s.read()
    sample = {
        'class': 'TPV',
        'lat': -1.23,
        'lon': 2.34,
        'speed': 1.5,
        'track': 45.0,
        'epx': 2.0,
        'epy': 2.0,
    }
    s.update_gpsd_cache(sample)
    d2 = s.read()
    assert abs(d2['lat'] - (-1.23)) < 1e-6
    assert abs(d2['lon'] - 2.34) < 1e-6
    # speed may be rounded in read()
    assert abs(d2['speed_m_s'] - 1.5) < 0.001
    print('  OK')
except Exception:
    failures += 1
    print('  FAIL')
    traceback.print_exc()

if failures:
    print('\nSOME TESTS FAILED: %d' % failures)
    sys.exit(2)
else:
    print('\nALL TESTS PASSED')
    sys.exit(0)
