#!/usr/bin/env python3
"""Headless magnetometer calibrator for GY-87.

Usage:
  sudo python3 tools/mag_calibrate.py --duration 20 --outfile /path/to/mag_cal.json

The script will run `SensorReader.start_mag_cal` in a thread and print progress
percentages to stdout while running.
"""
import argparse
import sys
import time
import json
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, '/home/nael/PiPy_RC_Car/src')
from sensors import SensorReader


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--duration', type=float, default=20.0, help='calibration duration seconds')
    p.add_argument('--interval', type=float, default=1.0, help='progress update interval seconds')
    p.add_argument('--outfile', type=str, default=None, help='where to save mag calibration JSON (default project root mag_cal.json)')
    p.add_argument('--no-save', action='store_true', help='do not save calibration file')
    args = p.parse_args()

    print('starting mag calibration: duration={}s'.format(args.duration))
    r = SensorReader(use_hardware=True)
    if not getattr(r, '_has_mag', False):
        print('magnetometer not detected on I2C bus; aborting')
        sys.exit(2)

    def _cal_block():
        try:
            return r.start_mag_cal(duration=args.duration, sample_interval=0.05, filepath=args.outfile, save=(not args.no_save))
        except Exception as e:
            return {'error': str(e)}

    with ThreadPoolExecutor(max_workers=1) as ex:
        fut = ex.submit(_cal_block)
        start = time.time()
        try:
            while not fut.done():
                elapsed = time.time() - start
                pct = int(min(100, max(0, (elapsed / max(0.01, args.duration)) * 100)))
                print('\rprogress: {}%'.format(pct), end='', flush=True)
                time.sleep(args.interval)
            res = fut.result()
            print('\rprogress: 100%')
            print('calibration result:')
            print(json.dumps(res, indent=2))
            if not args.no_save:
                print('saved calibration to', args.outfile or 'mag_cal.json')
        except KeyboardInterrupt:
            print('\ncalibration cancelled by user')
            sys.exit(1)

if __name__ == '__main__':
    main()
