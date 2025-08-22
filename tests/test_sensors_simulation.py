import time
from src.sensors import SensorReader

def test_simulation_read_returns_dict():
    s = SensorReader(use_hardware=False)
    d = s.read()
    assert isinstance(d, dict)
    assert 'lat' in d and 'lon' in d and 'yaw' in d
    assert isinstance(d['lat'], float)
    assert isinstance(d['lon'], float)

