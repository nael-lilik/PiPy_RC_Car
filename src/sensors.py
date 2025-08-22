"""Sensor reader with optional hardware support (GPS + GY-87) and simulation fallback.

Provides SensorReader.read() -> dict with keys:
 lat, lon, yaw, pitch, roll, speed_m_s, battery_v, hdop, timestamp

When `use_hardware=True` the reader will attempt to use:
 - GPS via serial (pynmea2)
 - MPU6050 (accelerometer + gyro) via I2C (smbus2)
 - HMC5883L magnetometer via I2C
 - Madgwick AHRS from `ahrs` for orientation fusion

If hardware or libraries are missing the class falls back to a simulated circular path.
"""

import time
import math
import logging
import os
import glob
import json
import subprocess
import shutil

LOG = logging.getLogger("sensors")

# Optional dependencies
GPS_AVAILABLE = False
I2C_AVAILABLE = False
AHRS_AVAILABLE = False

try:
    import pynmea2
    import serial
    GPS_AVAILABLE = True
except Exception:
    GPS_AVAILABLE = False

try:
    from smbus2 import SMBus
    I2C_AVAILABLE = True
except Exception:
    I2C_AVAILABLE = False

try:
    import numpy as np
    from ahrs.filters import Madgwick
    AHRS_AVAILABLE = True
except Exception:
    AHRS_AVAILABLE = False


class SensorReader:
    def __init__(self, use_hardware=False, gps_port=None, gps_baud=9600):
        # enable hardware mode if requested; specific subsystems are probed
        self.use_hardware = bool(use_hardware)
        self.gps_port = gps_port
        self.gps_baud = gps_baud
        self._start_time = time.time()
        self._sim_lat = -6.200000
        self._sim_lon = 106.816666
        self._sim_heading = 90.0
        self._sim_speed = 0.5

        # AHRS filter state
        self._madgwick = None
        self._last_ts = None
        # cache populated by external gpsd watcher (if used)
        self._gpsd_cache = None
        self._gpsd_cache_ts = 0.0
        # raw sensor scaling (MPU6050 typical)
        self._acc_scale = 16384.0
        self._gyro_scale = 131.0
        # hardware presence flags
        self._has_mpu = False
        self._has_mag = False

        # Detect gpsd/gpspipe availability (prefer using gpsd JSON if present)
        self._use_gpsd = False
        try:
            if shutil.which('gpspipe') and os.path.exists('/var/run/gpsd.sock'):
                self._use_gpsd = True
                LOG.info('gpsd/gpspipe found, will use gpsd JSON for GPS reads')
        except Exception:
            self._use_gpsd = False

        # Hardware init: serial GPS, I2C bus, MPU wake/bypass and mag detect
        if self.use_hardware:
            try:
                # If gpsd not used, try opening serial GPS
                if not self._use_gpsd:
                    if not self.gps_port:
                        self.gps_port = self._auto_detect_serial()
                    if self.gps_port and GPS_AVAILABLE:
                        LOG.info('opening GPS serial port: %s', self.gps_port)
                        try:
                            self.ser = serial.Serial(self.gps_port, self.gps_baud, timeout=1)
                        except Exception:
                            LOG.debug('failed to open GPS serial port', exc_info=True)
                    else:
                        LOG.info('no serial GPS configured or pynmea2 missing; relying on gpsd if available')

                # open I2C bus (Raspberry Pi usually bus 1) if available
                if I2C_AVAILABLE:
                    try:
                        self.bus = SMBus(1)
                    except Exception:
                        self.bus = None
                else:
                    self.bus = None

                if self.bus is not None:
                    # try to wake MPU and enable bypass; mark presence if successful
                    try:
                        self._enable_mpu_and_bypass()
                        self._has_mpu = True
                    except Exception:
                        LOG.debug('MPU wake/bypass failed', exc_info=True)
                    # probe magnetometer
                    try:
                        self._detect_mag()
                    except Exception:
                        LOG.debug('magnetometer detect failed', exc_info=True)

                # initialize AHRS if available
                try:
                    if AHRS_AVAILABLE:
                        self._madgwick = Madgwick()
                    else:
                        self._madgwick = None
                except Exception:
                    self._madgwick = None
            except Exception as e:
                LOG.exception('hardware init partial failure, continuing with what is available: %s', e)

    def update_gpsd_cache(self, tpv_json: dict):
        """Called by an external watcher to update latest gpsd TPV JSON.

        We accept the structure and store useful fields so read() can prefer
        cached values and avoid spawning gpspipe frequently.
        """
        try:
            if not isinstance(tpv_json, dict):
                return
            # only consider TPV class
            if tpv_json.get('class') != 'TPV':
                return
            lat = tpv_json.get('lat')
            lon = tpv_json.get('lon')
            speed = tpv_json.get('speed')
            track = tpv_json.get('track')
            epx = tpv_json.get('epx')
            epy = tpv_json.get('epy')
            hdop = None
            try:
                if epx is not None and epy is not None:
                    hdop = float(max(epx, epy))
            except Exception:
                hdop = None
            now = time.time()
            self._gpsd_cache = {
                'lat': float(lat) if lat not in (None, '') else None,
                'lon': float(lon) if lon not in (None, '') else None,
                'speed_m_s': float(speed) if speed not in (None, '') else None,
                'track_true': float(track) if track not in (None, '') else None,
                'hdop': hdop,
                'timestamp': now,
            }
            self._gpsd_cache_ts = now
        except Exception:
            LOG.exception('failed to update gpsd cache')

    def _enable_mpu_and_bypass(self):
        """Wake MPU6050 and set I2C_BYPASS_EN on INT_PIN_CFG so the magnetometer
        on the auxiliary bus becomes directly accessible on the main I2C bus.
        This is safe to call repeatedly and will quietly fail if the device
        is not present.
        """
        if self.bus is None:
            return
        MPU_ADDR = 0x68
        PWR_MGMT_1 = 0x6B
        INT_PIN_CFG = 0x37
        try:
            # wake device
            try:
                self.bus.write_byte_data(MPU_ADDR, PWR_MGMT_1, 0x00)
            except Exception:
                # some boards may require different sequencing; ignore if fails
                pass
            # read current INT_PIN_CFG and set bit 1 (I2C_BYPASS_EN)
            try:
                cur = self.bus.read_byte_data(MPU_ADDR, INT_PIN_CFG)
                new = cur | 0x02
                if new != cur:
                    self.bus.write_byte_data(MPU_ADDR, INT_PIN_CFG, new)
            except Exception:
                # if read/write fails, continue without bypass
                pass
        except Exception:
            raise

    def _detect_mag(self):
        """Probe common magnetometer addresses for HMC5883L/QMC5883L and set
        `_has_mag` if a responsive device is found. If HMC5883L is present we
        also read its ID registers for additional verification.
        """
        if self.bus is None:
            return
        # common addresses
        candidates = [0x1E, 0x0D]
        for addr in candidates:
            try:
                # try reading a few registers (ID regs for HMC or ctrl for QMC)
                if addr == 0x1E:
                    # HMC5883L ID registers 0x0A..0x0C
                    a = self.bus.read_byte_data(addr, 0x0A)
                    b = self.bus.read_byte_data(addr, 0x0B)
                    c = self.bus.read_byte_data(addr, 0x0C)
                    idstr = ''.join([chr(x) for x in (a, b, c)])
                    LOG.info('magnetometer at 0x%02x reports ID %r', addr, idstr)
                    self._has_mag = True
                    return
                else:
                    # QMC5883L has register 0x00 readable for some clones
                    _ = self.bus.read_byte_data(addr, 0x00)
                    LOG.info('magnetometer responsive at 0x%02x', addr)
                    self._has_mag = True
                    return
            except Exception:
                continue

    # Magnetometer calibration storage
    def save_mag_cal(self, filepath=None):
        """Save computed mag calibration (bias and scale) to JSON file."""
        if filepath is None:
            filepath = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'mag_cal.json'))
        if getattr(self, '_mag_bias', None) is None or getattr(self, '_mag_scale', None) is None:
            raise RuntimeError('no mag calibration present to save')
        data = {
            'bias': [float(x) for x in (self._mag_bias.tolist() if hasattr(self._mag_bias, 'tolist') else self._mag_bias)],
            'scale': [float(x) for x in (self._mag_scale.tolist() if hasattr(self._mag_scale, 'tolist') else self._mag_scale)],
        }
        with open(filepath, 'w') as fh:
            json.dump(data, fh)
        LOG.info('mag calibration saved to %s', filepath)

    def load_mag_cal(self, filepath=None):
        """Load mag calibration file produced by `start_mag_cal`/`save_mag_cal`.

        Sets `_mag_bias` and `_mag_scale` as numpy arrays (or lists if numpy
        not available).
        """
        if filepath is None:
            filepath = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'mag_cal.json'))
        if not os.path.exists(filepath):
            raise FileNotFoundError(filepath)
        with open(filepath, 'r') as fh:
            data = json.load(fh)
        bias = data.get('bias')
        scale = data.get('scale')
        if bias is None or scale is None:
            raise RuntimeError('invalid mag cal file')
        if 'numpy' in globals() and getattr(__import__('numpy'), 'array', None):
            self._mag_bias = __import__('numpy').array(bias, dtype=float)
            self._mag_scale = __import__('numpy').array(scale, dtype=float)
        else:
            self._mag_bias = [float(x) for x in bias]
            self._mag_scale = [float(x) for x in scale]
        LOG.info('mag calibration loaded from %s', filepath)

    def start_mag_cal(self, duration=20.0, sample_interval=0.05, filepath=None, save=True):
        """Collect magnetometer samples for `duration` seconds and compute
        simple hard-iron bias and per-axis scale correction.

        Algorithm (basic): collect min/max per axis, bias = (max+min)/2,
        scale = avg(range)/range_axis to normalize ranges.

        Returns dict with bias and scale.
        """
        if not self._has_mag or self.bus is None:
            raise RuntimeError('magnetometer not present')
        HMC_ADDR = 0x1E
        read_regs = (0x03, 0x04, 0x05, 0x06, 0x07, 0x08)
        start = time.time()
        mins = [float('inf')] * 3
        maxs = [float('-inf')] * 3
        def _to_intm(h, l):
            v = (h << 8) | l
            if v & 0x8000:
                v = -((65535 - v) + 1)
            return v

        while time.time() - start < float(duration):
            try:
                rawm = self.bus.read_i2c_block_data(HMC_ADDR, 0x03, 6)
                mx = _to_intm(rawm[0], rawm[1])
                mz = _to_intm(rawm[2], rawm[3])
                my = _to_intm(rawm[4], rawm[5])
                arr = [float(mx), float(my), float(mz)]
                for i in range(3):
                    if arr[i] < mins[i]:
                        mins[i] = arr[i]
                    if arr[i] > maxs[i]:
                        maxs[i] = arr[i]
            except Exception:
                # ignore sporadic read errors during rotation
                pass
            time.sleep(float(sample_interval))

        # compute bias and scale
        ranges = [maxs[i] - mins[i] if maxs[i] > mins[i] else 1.0 for i in range(3)]
        bias = [(maxs[i] + mins[i]) / 2.0 for i in range(3)]
        avg_range = sum(ranges) / 3.0 if sum(ranges) > 0 else 1.0
        scale = [avg_range / r if r > 0 else 1.0 for r in ranges]

        if 'numpy' in globals() and getattr(__import__('numpy'), 'array', None):
            self._mag_bias = __import__('numpy').array(bias, dtype=float)
            self._mag_scale = __import__('numpy').array(scale, dtype=float)
        else:
            self._mag_bias = bias
            self._mag_scale = scale

        result = {'bias': [float(x) for x in bias], 'scale': [float(x) for x in scale]}
        if save:
            try:
                self.save_mag_cal(filepath)
            except Exception:
                LOG.exception('failed to save mag cal')
        LOG.info('mag calibration complete: %s', result)
        return result

    def _auto_detect_serial(self):
        """Return the best candidate serial device path or None.

        Preference order:
        1. /dev/serial0
        2. /dev/ttyAMA0, /dev/ttyS0
        3. first /dev/ttyUSB* or /dev/ttyACM*
        """
        candidates = ['/dev/serial0', '/dev/ttyAMA0', '/dev/ttyS0']
        for c in candidates:
            if os.path.exists(c):
                return c
        # fallback to USB/ACM adapters
        for pattern in ('/dev/ttyUSB*', '/dev/ttyACM*'):
            matches = glob.glob(pattern)
            if matches:
                # choose first
                return matches[0]
        return None

    def read(self):
        ts = time.time()
        if self.use_hardware:
            data = {'lat': None, 'lon': None, 'hdop': None, 'speed_m_s': None, 'track_true': None}

            # Prefer recent gpsd cache if present (avoids repeatedly spawning gpspipe)
            try:
                if self._gpsd_cache and (time.time() - getattr(self, '_gpsd_cache_ts', 0.0)) < 2.0:
                    c = self._gpsd_cache
                    data['lat'] = c.get('lat')
                    data['lon'] = c.get('lon')
                    data['speed_m_s'] = c.get('speed_m_s')
                    data['track_true'] = c.get('track_true')
                    data['hdop'] = c.get('hdop')
            except Exception:
                pass

            # 1) Try gpsd/gpspipe JSON (preferred when gpsd is running)
            if getattr(self, '_use_gpsd', False):
                try:
                    # call gpspipe -w -n 5 to get a few JSON TPV reports
                    p = subprocess.run(['gpspipe', '-w', '-n', '5'], capture_output=True, text=True, timeout=2)
                    out = p.stdout.splitlines()
                    for line in out:
                        if not line:
                            continue
                        try:
                            j = json.loads(line)
                        except Exception:
                            continue
                        # TPV class has lat, lon, speed, ept/epx/epy
                        if j.get('class') == 'TPV':
                            if 'lat' in j and 'lon' in j:
                                try:
                                    data['lat'] = float(j.get('lat'))
                                    data['lon'] = float(j.get('lon'))
                                except Exception:
                                    pass
                            # speed in m/s from gpsd
                            if 'speed' in j:
                                try:
                                    data['speed_m_s'] = float(j.get('speed'))
                                except Exception:
                                    pass
                            # horizontal accuracy
                            if 'epx' in j or 'epy' in j or 'eps' in j:
                                try:
                                    # approximate hdop from epx/epy if available
                                    data['hdop'] = float(j.get('epx', j.get('epy', 1.0)))
                                except Exception:
                                    pass
                            # track/trackTrue
                            if 'track' in j:
                                try:
                                    data['track_true'] = float(j.get('track'))
                                except Exception:
                                    pass
                except Exception:
                    # ignore gpsd read failures and fall back to serial/NMEA
                    pass

            # 2) If gpsd did not produce lat/lon, try direct serial NMEA if available
            if data.get('lat') in (None, 0, 0.0) and hasattr(self, 'ser') and GPS_AVAILABLE:
                try:
                    start = time.time()
                    lines_read = 0
                    while time.time() - start < 0.5 and lines_read < 20:
                        line = self.ser.readline().decode(errors='ignore')
                        lines_read += 1
                        if not line or not line.startswith('$'):
                            continue
                        try:
                            msg = pynmea2.parse(line)
                        except Exception:
                            continue

                        stype = getattr(msg, 'sentence_type', None)
                        if stype == 'GGA' or type(msg).__name__.endswith('GGA'):
                            try:
                                if getattr(msg, 'latitude', None) is not None and getattr(msg, 'longitude', None) is not None:
                                    data['lat'] = msg.latitude
                                    data['lon'] = msg.longitude
                                if hasattr(msg, 'horizontal_dil'):
                                    try:
                                        data['hdop'] = float(msg.horizontal_dil)
                                    except Exception:
                                        pass
                            except Exception:
                                pass
                        elif stype == 'RMC' or type(msg).__name__.endswith('RMC'):
                            try:
                                status = getattr(msg, 'status', None)
                                if status in (None, 'A'):
                                    if getattr(msg, 'latitude', None) is not None and getattr(msg, 'longitude', None) is not None:
                                        data['lat'] = msg.latitude
                                        data['lon'] = msg.longitude
                                    spd = getattr(msg, 'spd_over_grnd', None) or getattr(msg, 'spd_over_grnd_knots', None) or getattr(msg, 'speed_over_ground', None)
                                    try:
                                        if spd is not None and str(spd) != '':
                                            kn = float(spd)
                                            data['speed_m_s'] = kn * 0.514444
                                    except Exception:
                                        pass
                                    tc = getattr(msg, 'true_course', None) or getattr(msg, 'track_true', None)
                                    try:
                                        if tc is not None and str(tc) != '':
                                            data['track_true'] = float(tc)
                                    except Exception:
                                        pass
                            except Exception:
                                pass
                        elif stype == 'VTG' or type(msg).__name__.endswith('VTG'):
                            try:
                                tc = getattr(msg, 'track_true', None) or getattr(msg, 'true_course', None)
                                if tc is not None and str(tc) != '':
                                    try:
                                        data['track_true'] = float(tc)
                                    except Exception:
                                        pass
                                kmh = getattr(msg, 'spd_over_grnd_kmph', None)
                                kts = getattr(msg, 'spd_over_grnd', None) or getattr(msg, 'spd_over_grnd_kts', None)
                                try:
                                    if kmh is not None and str(kmh) != '':
                                        data['speed_m_s'] = float(kmh) / 3.6
                                    elif kts is not None and str(kts) != '':
                                        data['speed_m_s'] = float(kts) * 0.514444
                                except Exception:
                                    pass
                            except Exception:
                                pass
                except Exception:
                    pass

            # Read IMU (MPU6050) accel + gyro
            accel = None
            gyro = None
            mag = None
            try:
                MPU_ADDR = 0x68
                PWR_MGMT_1 = 0x6B
                ACCEL_XOUT_H = 0x3B
                GYRO_XOUT_H = 0x43
                # wake up
                try:
                    self.bus.write_byte_data(MPU_ADDR, PWR_MGMT_1, 0)
                except Exception:
                    pass
                raw = self.bus.read_i2c_block_data(MPU_ADDR, ACCEL_XOUT_H, 14)

                def _to_int(h, l):
                    v = (h << 8) | l
                    if v & 0x8000:
                        v = -((65535 - v) + 1)
                    return v

                ax = _to_int(raw[0], raw[1]) / self._acc_scale
                ay = _to_int(raw[2], raw[3]) / self._acc_scale
                az = _to_int(raw[4], raw[5]) / self._acc_scale
                gx = _to_int(raw[8], raw[9]) / self._gyro_scale
                gy = _to_int(raw[10], raw[11]) / self._gyro_scale
                gz = _to_int(raw[12], raw[13]) / self._gyro_scale
                accel = np.array([ax, ay, az])
                gyro = np.array([gx, gy, gz])
            except Exception:
                accel = None
                gyro = None

            # Read magnetometer (HMC5883L)
            try:
                HMC_ADDR = 0x1E
                rawm = self.bus.read_i2c_block_data(HMC_ADDR, 0x03, 6)
                def _to_intm(h, l):
                    v = (h << 8) | l
                    if v & 0x8000:
                        v = -((65535 - v) + 1)
                    return v
                mx = _to_intm(rawm[0], rawm[1])
                mz = _to_intm(rawm[2], rawm[3])
                my = _to_intm(rawm[4], rawm[5])
                raw_mag = [float(mx), float(my), float(mz)]
                try:
                    # apply calibration if present
                    if getattr(self, '_mag_bias', None) is not None and getattr(self, '_mag_scale', None) is not None:
                        if 'numpy' in globals() and getattr(__import__('numpy'), 'array', None):
                            mag = __import__('numpy').array(raw_mag, dtype=float)
                            mag = (mag - self._mag_bias) * self._mag_scale
                        else:
                            mag = [ (raw_mag[i] - self._mag_bias[i]) * self._mag_scale[i] for i in range(3) ]
                    else:
                        if 'numpy' in globals() and getattr(__import__('numpy'), 'array', None):
                            mag = __import__('numpy').array(raw_mag, dtype=float)
                        else:
                            mag = raw_mag
                except Exception:
                    mag = __import__('numpy').array(raw_mag, dtype=float) if 'numpy' in globals() else raw_mag
            except Exception:
                mag = None

            yaw = pitch = roll = 0.0
            try:
                if self._madgwick is not None and accel is not None and gyro is not None:
                    if self._last_ts is None:
                        dt = 0.01
                    else:
                        dt = max(1e-3, ts - self._last_ts)
                    self._last_ts = ts
                    # ahrs.Madgwick API varies; prefer MARG update if available
                    try:
                        q = self._madgwick.updateMARG(self._madgwick.quaternion, gyr=gyro, acc=accel, mag=mag, dt=dt)
                    except Exception:
                        try:
                            q = self._madgwick.updateIMU(self._madgwick.quaternion, gyr=gyro, acc=accel, dt=dt)
                        except Exception:
                            q = None

                    if q is not None:
                        # quaternion to euler
                        w, x, yq, z = q
                        ysqr = yq * yq
                        t0 = +2.0 * (w * x + yq * z)
                        t1 = +1.0 - 2.0 * (x * x + ysqr)
                        roll = math.degrees(math.atan2(t0, t1))
                        t2 = +2.0 * (w * yq - z * x)
                        t2 = +1.0 if t2 > +1.0 else t2
                        t2 = -1.0 if t2 < -1.0 else t2
                        pitch = math.degrees(math.asin(t2))
                        t3 = +2.0 * (w * z + x * yq)
                        t4 = +1.0 - 2.0 * (ysqr + z * z)
                        yaw = (math.degrees(math.atan2(t3, t4)) + 360.0) % 360.0
                    else:
                        # AHRS update returned no quaternion; fall back to simple
                        # accel/mag based estimate below
                        q = None
                else:
                    q = None

                # If AHRS didn't produce orientation, compute simple roll/pitch
                # from accelerometer and heading from magnetometer as a fallback.
                if q is None:
                    try:
                        # compute roll/pitch from accel if available
                        if accel is not None:
                            # accel may be numpy array or list
                            ax = float(accel[0])
                            ay = float(accel[1])
                            az = float(accel[2])
                            roll = math.degrees(math.atan2(ay, az))
                            pitch = math.degrees(math.atan2(-ax, math.sqrt(ay * ay + az * az)))
                        else:
                            roll = 0.0
                            pitch = 0.0

                        # compute heading from magnetometer. If accel present, do
                        # a basic tilt-compensated heading; otherwise use planar arctan2.
                        if mag is not None:
                            mx = float(mag[0])
                            my = float(mag[1])
                            mz = float(mag[2])
                            if accel is not None:
                                roll_rad = math.radians(roll)
                                pitch_rad = math.radians(pitch)
                                Xh = mx * math.cos(pitch_rad) + mz * math.sin(pitch_rad)
                                Yh = (mx * math.sin(roll_rad) * math.sin(pitch_rad)
                                      + my * math.cos(roll_rad)
                                      - mz * math.sin(roll_rad) * math.cos(pitch_rad))
                                yaw = (math.degrees(math.atan2(Yh, Xh)) + 360.0) % 360.0
                            else:
                                yaw = (math.degrees(math.atan2(my, mx)) + 360.0) % 360.0
                        else:
                            yaw = 0.0
                    except Exception:
                        yaw = pitch = roll = 0.0
            except Exception:
                yaw = pitch = roll = 0.0

            # speed estimation: prefer GPS speed when available
            speed = 0.0
            try:
                gps_speed = data.get('speed_m_s')
                if gps_speed is not None:
                    speed = float(gps_speed)
            except Exception:
                speed = 0.0
            battery = 12.0

            return {
                'lat': data.get('lat'),
                'lon': data.get('lon'),
                'yaw': round(yaw, 2),
                'pitch': round(pitch, 2),
                'roll': round(roll, 2),
                'speed_m_s': round(speed, 2),
                'battery_v': round(battery, 2),
                'hdop': data.get('hdop', 1.0),
                'timestamp': ts,
                # diagnostics: presence flags for IMU/magnetometer and sensor reads
                'has_mpu': bool(getattr(self, '_has_mpu', False)),
                'has_mag': bool(getattr(self, '_has_mag', False)),
                'accel_present': accel is not None,
                'gyro_present': gyro is not None,
                'mag_present': mag is not None,
            }

        # Simulation fallback
        dt = ts - self._start_time
        # simple circular path
        radius = 0.0003  # ~30m roughly
        angle = (dt * 0.05) % (2 * math.pi)
        self._sim_lat = -6.2000 + radius * math.cos(angle)
        self._sim_lon = 106.8166 + radius * math.sin(angle)
        self._sim_heading = (math.degrees(angle) + 90.0) % 360
        # small speed oscillation
        self._sim_speed = 0.3 + 0.2 * math.sin(dt * 0.2)
        battery = 12.6 - (dt / 3600.0) * 0.1  # slow drain

        return {
            'lat': round(self._sim_lat, 7),
            'lon': round(self._sim_lon, 7),
            'yaw': round(self._sim_heading, 2),
            'pitch': 0.0,
            'roll': 0.0,
            'speed_m_s': round(self._sim_speed, 2),
            'battery_v': round(battery, 2),
            'hdop': 0.9,
            'timestamp': ts,
        }
