from src.sensors import SensorReader


def test_gpsd_cache_affects_read():
    s = SensorReader(use_hardware=True)
    # In test environment we don't want to invoke gpspipe; prefer cache path
    s._use_gpsd = False
    # ensure cache empty
    s._gpsd_cache = None
    d1 = s.read()
    # prime cache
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
    assert abs(d2['speed_m_s'] - 1.5) < 1e-3
