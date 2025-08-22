"""Minimal RC Brain: WebSocket server + static HTTP server + telemetry loop.

Adds a simple mission-following loop that computes heading/distance to
current waypoint and broadcasts `cmd_vel` JSON messages to connected WS
clients. This is a proportional controller (P) for heading and a simple
distance-to-speed mapping for throttle.

Usage: python3 src/rc_brain.py [--hw]
"""

import asyncio
import json
import argparse
import logging
import threading
import time
import math
import os
from http.server import SimpleHTTPRequestHandler, HTTPServer
from pathlib import Path

import websockets

from sensors import SensorReader

logging.basicConfig(level=logging.INFO)
LOG = logging.getLogger('rc_brain')


def setup_file_logging(path: str | None):
    if not path:
        return
    try:
        # ensure parent dir exists
        os.makedirs(os.path.dirname(path), exist_ok=True)
        fh = logging.FileHandler(path)
        fh.setLevel(logging.INFO)
        fmt = logging.Formatter('%(asctime)s %(levelname)s %(name)s: %(message)s')
        fh.setFormatter(fmt)
        LOG.addHandler(fh)
        LOG.info('logging to file: %s', path)
    except Exception:
        LOG.exception('failed to configure file logging for %s', path)

WS_PORT = 8765
HTTP_PORT = 8000

clients = set()


def haversine_m(lat1, lon1, lat2, lon2):
    # returns distance in meters between two lat/lon
    R = 6371000.0
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi/2)**2 + math.cos(phi1)*math.cos(phi2)*math.sin(dlambda/2)**2
    return 2*R*math.atan2(math.sqrt(a), math.sqrt(1-a))


def bearing_deg(lat1, lon1, lat2, lon2):
    # returns bearing from 1->2 in degrees (0..360, 0 = north)
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    dlambda = math.radians(lon2 - lon1)
    x = math.sin(dlambda) * math.cos(phi2)
    y = math.cos(phi1)*math.sin(phi2) - math.sin(phi1)*math.cos(phi2)*math.cos(dlambda)
    theta = math.atan2(x, y)
    bearing = (math.degrees(theta) + 360) % 360
    return bearing


def angle_diff(target, source):
    # smallest signed difference target - source in degrees (-180..180)
    a = (target - source + 180) % 360 - 180
    return a


class MissionManager:
    def __init__(self):
        self.mission = []
        self.active = False
        self.idx = 0
        self.lock = asyncio.Lock()

    async def upload(self, m):
        async with self.lock:
            # expect list of {id, lat, lon, speed, approach_radius}
            self.mission = [dict(wp) for wp in m]
            self.idx = 0
            self.active = False
            LOG.info('mission uploaded: %d waypoints', len(self.mission))

    async def start(self):
        async with self.lock:
            if self.mission:
                self.active = True
                self.idx = 0
                LOG.info('mission started')

    async def stop(self):
        async with self.lock:
            self.active = False
            LOG.info('mission stopped')

    async def current_wp(self):
        async with self.lock:
            if self.active and 0 <= self.idx < len(self.mission):
                return self.mission[self.idx]
            return None

    async def advance(self):
        async with self.lock:
            self.idx += 1
            if self.idx >= len(self.mission):
                LOG.info('mission complete')
                self.active = False


mission_mgr = MissionManager()


async def ws_handler(websocket):
    # recent websockets versions call handler with a single protocol argument
    path = getattr(websocket, 'path', None)
    LOG.info('WS client connected: %s path=%s', websocket.remote_address, path)
    clients.add(websocket)
    try:
        async for message in websocket:
            try:
                data = json.loads(message)
            except Exception:
                LOG.warning('invalid json from client: %s', message)
                continue
            typ = data.get('type')
            if typ == 'ping':
                await websocket.send(json.dumps({'type': 'pong', 'ts': time.time()}))
            elif typ == 'mission_upload':
                await mission_mgr.upload(data.get('mission', []))
            elif typ == 'start_mission':
                await mission_mgr.start()
            elif typ == 'stop_mission':
                await mission_mgr.stop()
            elif typ == 'mag_cal_start':
                # request magnetometer calibration on the sensor reader
                # duration may be provided; spawn background task so ws loop stays responsive
                dur = float(data.get('duration', 20))
                LOG.info('requested mag calibration dur=%s', dur)
                # schedule background calibration task
                async def _run_cal(ws, duration):
                    try:
                        # inform client calibration started
                        try:
                            await ws.send(json.dumps({'type': 'mag_cal_progress', 'progress': 0}))
                        except Exception:
                            pass
                        # run blocking calibration in threadpool
                        loop = asyncio.get_running_loop()
                        start = loop.time()
                        # call start_mag_cal which blocks; provide small duration
                        def _cal_block():
                            try:
                                return sensor_reader.start_mag_cal(duration=duration, save=True)
                            except Exception as e:
                                return {'error': str(e)}
                        fut = loop.run_in_executor(None, _cal_block)
                        # while waiting, periodically send progress updates relative to duration
                        while not fut.done():
                            elapsed = loop.time() - start
                            pct = int(min(100, max(0, (elapsed / max(0.01, duration)) * 100)))
                            try:
                                await ws.send(json.dumps({'type': 'mag_cal_progress', 'progress': pct}))
                            except Exception:
                                pass
                            await asyncio.sleep(1.0)
                        res = await fut
                        # final update
                        try:
                            await ws.send(json.dumps({'type': 'mag_cal_progress', 'progress': 100}))
                            await ws.send(json.dumps({'type': 'mag_cal_done', 'result': res}))
                        except Exception:
                            pass
                    except Exception:
                        LOG.exception('mag cal task failed')

                # start background cal and don't await it here
                asyncio.create_task(_run_cal(websocket, dur))
            elif typ == 'connect_rc_wifi':
                # request to configure provided wifi interface to join RC AP
                # payload: {iface, ssid, psk, rc_ip, brain_ip}
                params = data.copy()
                LOG.info('requested connect_rc_wifi: %s', {k: params.get(k) for k in ('iface','ssid','rc_ip','brain_ip')})

                async def _run_connect(ws, params):
                    try:
                        loop = asyncio.get_running_loop()

                        def _connect_block(p):
                            import subprocess, tempfile, os, shlex
                            out = []
                            iface = p.get('iface') or 'wlan1'
                            ssid = p.get('ssid') or ''
                            psk = p.get('psk') or ''
                            rc_ip = p.get('rc_ip') or '192.168.4.1'
                            brain_ip = p.get('brain_ip') or '192.168.4.200'
                            try:
                                # basic validation
                                if not ssid:
                                    return {'ok': False, 'error': 'missing ssid'}
                                # check ip tool availability
                                which = shutil.which('ip') if 'shutil' in globals() else None
                                # Step 1: bring interface up
                                out.append('bringing interface %s up' % iface)
                                subprocess.run(['ip', 'link', 'set', iface, 'up'], check=False)
                                # Step 2: write a temporary wpa_supplicant conf
                                conf_text = 'ctrl_interface=DIR=/run/wpa_supplicant GROUP=netdev\nupdate_config=1\nnetwork={\n    ssid="%s"\n    psk="%s"\n    key_mgmt=WPA-PSK\n}\n' % (ssid, psk)
                                tf = tempfile.NamedTemporaryFile(delete=False, prefix='rc_brain_wpa_', suffix='.conf')
                                tf.write(conf_text.encode('utf-8'))
                                tf.flush(); tf.close()
                                conf_path = tf.name
                                out.append('wrote wpa conf %s' % conf_path)
                                # prefer using system wpa_supplicant via wpa_cli if available
                                use_wpa_cli = False
                                try:
                                    import shutil
                                    ctrl_sock = f'/run/wpa_supplicant/{iface}'
                                    if os.path.exists(ctrl_sock) and shutil.which('wpa_cli'):
                                        use_wpa_cli = True
                                except Exception:
                                    use_wpa_cli = False

                                if use_wpa_cli:
                                    out.append('using wpa_cli to configure existing wpa_supplicant for %s' % iface)
                                    # add network via wpa_cli
                                    # create network and set params
                                    add = subprocess.run(['wpa_cli', '-i', iface, 'add_network'], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                                    nid = add.stdout.strip().splitlines()[-1] if add.stdout else ''
                                    try:
                                        nid = nid.strip()
                                        # set SSID and PSK
                                        subprocess.run(['wpa_cli', '-i', iface, 'set_network', nid, 'ssid', f'"{ssid}"'], check=False)
                                        subprocess.run(['wpa_cli', '-i', iface, 'set_network', nid, 'psk', f'"{psk}"'], check=False)
                                        subprocess.run(['wpa_cli', '-i', iface, 'set_network', nid, 'key_mgmt', 'WPA-PSK'], check=False)
                                        subprocess.run(['wpa_cli', '-i', iface, 'enable_network', nid], check=False)
                                        subprocess.run(['wpa_cli', '-i', iface, 'save_config'], check=False)
                                    except Exception as e:
                                        out.append('wpa_cli set_network failed: %s' % str(e))
                                    # poll status
                                    associated = False
                                    for _ in range(12):
                                        st = subprocess.run(['wpa_cli', '-i', iface, 'status'], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                                        sout = st.stdout or ''
                                        out.append('wpa_cli status: ' + sout.splitlines()[0] if sout else 'wpa_cli status empty')
                                        if 'wpa_state=COMPLETED' in sout or ('ssid=%s' % ssid) in sout:
                                            associated = True
                                            break
                                        time.sleep(1)
                                    out.append('associated=%s' % associated)
                                else:
                                    # stop any running wpa_supplicant on this iface (best effort)
                                    subprocess.run(['pkill', '-f', 'wpa_supplicant.*' + iface], check=False)
                                    # start wpa_supplicant for this iface
                                    out.append('starting wpa_supplicant on %s' % iface)
                                    # run in background (-B) and wait a short moment
                                    r = subprocess.run(['wpa_supplicant', '-B', '-i', iface, '-c', conf_path, '-D', 'nl80211'], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                                    out.append('wpa_supplicant rc=%s out=%s err=%s' % (r.returncode, r.stdout.strip(), r.stderr.strip()))
                                    # give it a few seconds to associate
                                    time.sleep(2)
                                # assign static IP to interface
                                out.append('assigning ip %s/24 to %s' % (brain_ip, iface))
                                subprocess.run(['ip', 'addr', 'flush', 'dev', iface], check=False)
                                subprocess.run(['ip', 'addr', 'add', brain_ip + '/24', 'dev', iface], check=False)
                                subprocess.run(['ip', 'link', 'set', iface, 'up'], check=False)
                                # add route to RC IP via interface
                                subprocess.run(['ip', 'route', 'add', rc_ip, 'dev', iface], check=False)
                                # test connectivity to RC; prefer association/IP presence, fallback to ping
                                out.append('checking association/ip and ping to %s' % rc_ip)
                                success = False
                                try:
                                    # if wpa_cli set associated True above, respect it
                                    if 'associated' in locals() and associated:
                                        out.append('association detected via wpa_cli')
                                        success = True
                                except Exception:
                                    pass
                                # check if interface has the requested brain_ip assigned
                                try:
                                    ia = subprocess.run(['ip', 'addr', 'show', iface], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                                    out.append('ip addr show result lines=%d' % (len(ia.stdout.splitlines()) if ia.stdout else 0))
                                    if brain_ip and (brain_ip in ia.stdout):
                                        out.append('brain_ip %s present on %s' % (brain_ip, iface))
                                        success = True
                                except Exception as e:
                                    out.append('ip addr show failed: %s' % str(e))
                                # finally try ping if still not successful
                                if not success:
                                    out.append('pinging rc at %s' % rc_ip)
                                    pr = subprocess.run(['ping', '-c', '2', '-W', '2', rc_ip], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                                    out.append('ping rc rc=%s out=%s' % (pr.returncode, pr.stdout.splitlines()[-1] if pr.stdout else ''))
                                    if pr.returncode == 0:
                                        success = True
                                # cleanup temp conf
                                try:
                                    os.unlink(conf_path)
                                except Exception:
                                    pass
                                return {'ok': success, 'log': out, 'rc': pr.returncode}
                            except Exception as e:
                                return {'ok': False, 'error': str(e), 'log': out}

                        # run blocking connect sequence in executor
                        fut = loop.run_in_executor(None, _connect_block, params)
                        # while waiting, send periodic progress
                        start = loop.time()
                        while not fut.done():
                            elapsed = int(loop.time() - start)
                            try:
                                await ws.send(json.dumps({'type': 'wifi_connect_progress', 'progress': min(95, elapsed * 10)}))
                            except Exception:
                                pass
                            await asyncio.sleep(1.0)
                        res = await fut
                        # final update
                        try:
                            await ws.send(json.dumps({'type': 'wifi_connect_progress', 'progress': 100}))
                            await ws.send(json.dumps({'type': 'wifi_connect_done', 'result': res}))
                        except Exception:
                            pass
                    except Exception:
                        LOG.exception('wifi connect task failed')

                asyncio.create_task(_run_connect(websocket, params))
            elif typ == 'disconnect_rc_wifi':
                params = data.copy()
                iface = params.get('iface') or 'wlan1'
                LOG.info('requested disconnect_rc_wifi on %s', iface)
                async def _run_disconnect(ws, iface_name):
                    try:
                        loop = asyncio.get_running_loop()
                        def _do_disc(ifn):
                            import subprocess
                            out = []
                            try:
                                subprocess.run(['pkill', '-f', 'wpa_supplicant.*' + ifn], check=False)
                                subprocess.run(['ip', 'link', 'set', ifn, 'down'], check=False)
                                out.append('brought %s down' % ifn)
                                return {'ok': True, 'log': out}
                            except Exception as e:
                                return {'ok': False, 'error': str(e), 'log': out}
                        fut = loop.run_in_executor(None, _do_disc, iface_name)
                        res = await fut
                        try:
                            await ws.send(json.dumps({'type': 'wifi_disconnect_done', 'result': res}))
                        except Exception:
                            pass
                    except Exception:
                        LOG.exception('disconnect task failed')
                asyncio.create_task(_run_disconnect(websocket, iface))
            elif typ == 'list_net_ifaces':
                # return a list of network interfaces with basic flags (wireless, usb)
                async def _list_ifaces(ws):
                    try:
                        loop = asyncio.get_running_loop()
                        def _do_list():
                            import subprocess, os
                            res = []
                            try:
                                out = subprocess.run(['ip', '-o', 'link'], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                                lines = out.stdout.splitlines()
                                for ln in lines:
                                    # format: '1: lo: <LOOPBACK,UP,LOWER_UP> mtu 65536 ...'
                                    parts = ln.split(':', 2)
                                    if len(parts) < 2:
                                        continue
                                    idx_name = parts[1].strip()
                                    name = idx_name.split('@')[0]
                                    # state detection
                                    state = 'unknown'
                                    try:
                                        # read operstate
                                        with open(f'/sys/class/net/{name}/operstate', 'r') as f:
                                            state = f.read().strip()
                                    except Exception:
                                        pass
                                    is_wireless = os.path.isdir(f'/sys/class/net/{name}/wireless')
                                    # detect if device path contains usb
                                    is_usb = False
                                    try:
                                        devpath = os.path.realpath(f'/sys/class/net/{name}/device')
                                        if '/usb' in devpath or '/bus/usb' in devpath:
                                            is_usb = True
                                    except Exception:
                                        pass
                                    res.append({'name': name, 'state': state, 'wireless': bool(is_wireless), 'usb': bool(is_usb)})
                            except Exception as e:
                                return {'error': str(e)}
                            return {'ifaces': res}
                        fut = loop.run_in_executor(None, _do_list)
                        ans = await fut
                        try:
                            await ws.send(json.dumps({'type': 'iface_list', **ans}))
                        except Exception:
                            pass
                    except Exception:
                        LOG.exception('iface list task failed')
                asyncio.create_task(_list_ifaces(websocket))
            else:
                LOG.info('ws msg: %s', data)
    except websockets.ConnectionClosed:
        LOG.info('WS client disconnected')
    finally:
        clients.discard(websocket)


def start_http_server(root_dir: str, port: int = HTTP_PORT):
    class C(SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(root_dir), **kwargs)

    httpd = HTTPServer(('0.0.0.0', port), C)
    LOG.info('Starting static HTTP server on http://0.0.0.0:%d (serving %s)', port, root_dir)
    httpd.serve_forever()


async def telemetry_broadcast(sensor_reader: SensorReader, interval: float = 0.5):
    while True:
        data = sensor_reader.read()
        msg = {'type': 'telemetry', **data}
        to_remove = []
        if clients:
            payload = json.dumps(msg)
            for ws in list(clients):
                try:
                    await ws.send(payload)
                except Exception:
                    LOG.exception('failed to send telemetry to client')
                    to_remove.append(ws)
        for r in to_remove:
            clients.discard(r)
        await asyncio.sleep(interval)


async def mission_loop(sensor_reader: SensorReader, interval: float = 0.2):
    seq = 0
    KP_HEADING = 0.8  # deg output per degree error
    MAX_STEER = 45.0  # degrees
    while True:
        wp = await mission_mgr.current_wp()
        sensor = sensor_reader.read()
        lat = sensor.get('lat')
        lon = sensor.get('lon')
        yaw = sensor.get('yaw', 0.0)

        if wp and lat is not None and lon is not None:
            dist = haversine_m(lat, lon, wp['lat'], wp['lon'])
            target_b = bearing_deg(lat, lon, wp['lat'], wp['lon'])
            err = angle_diff(target_b, yaw)
            steer = max(-MAX_STEER, min(MAX_STEER, KP_HEADING * err))

            # throttle: scale by distance up to requested speed
            max_speed = wp.get('speed', 0.5)
            approach = wp.get('approach_radius', 1.5)
            if dist < approach:
                # reached
                LOG.info('reached wp idx=%s dist=%.2fm', mission_mgr.idx, dist)
                await mission_mgr.advance()
                linear = 0.0
            else:
                # simple linear ramp
                linear = max_speed * min(1.0, dist / (approach * 4.0))

            cmd = {'type': 'cmd_vel', 'linear_m_s': linear, 'angular_deg_s': steer, 'seq': seq}
            seq += 1
            payload = json.dumps(cmd)
            to_remove = []
            for ws in list(clients):
                try:
                    await ws.send(payload)
                except Exception:
                    LOG.exception('failed to send cmd to client')
                    to_remove.append(ws)
            for r in to_remove:
                clients.discard(r)
            LOG.debug('cmd sent %s (dist=%.2fm err=%.1f)', cmd, dist, err)
        await asyncio.sleep(interval)


async def gpsd_watcher(sensor_reader: SensorReader):
    """Runs gpspipe -w and forwards TPV JSON objects into sensor_reader cache.

    This allows a single long-running gpspipe process instead of repeatedly
    spawning it in SensorReader.read(). If gpspipe/gpsd are not available the
    task exits quickly.
    """
    import shutil, subprocess
    if not getattr(sensor_reader, '_use_gpsd', False):
        LOG.info('gpsd_watcher: gpsd not enabled, skipping')
        return

    if not shutil.which('gpspipe'):
        LOG.info('gpsd_watcher: gpspipe not found on PATH, skipping')
        return

    LOG.info('gpsd_watcher: starting gpspipe -w')
    # start gpspipe in a subprocess and read lines
    proc = subprocess.Popen(['gpspipe', '-w'], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    try:
        while True:
            line = proc.stdout.readline()
            if not line:
                await asyncio.sleep(0.1)
                continue
            try:
                j = json.loads(line)
            except Exception:
                continue
            # If TPV object, update sensor cache
            if j.get('class') == 'TPV':
                try:
                    sensor_reader.update_gpsd_cache(j)
                except Exception:
                    LOG.exception('gpsd_watcher: failed to update cache')
            await asyncio.sleep(0)
    except asyncio.CancelledError:
        LOG.info('gpsd_watcher: cancelled, terminating gpspipe')
        proc.terminate()
        raise
    except Exception:
        LOG.exception('gpsd_watcher: unexpected error')
    finally:
        try:
            proc.terminate()
        except Exception:
            pass


async def main_async(use_hw: bool):
    # project root (one level above src)
    project_root = Path(__file__).resolve().parents[1]
    sensor_reader = SensorReader(use_hardware=use_hw)
    # try to auto-load magnetometer calibration if present
    try:
        mag_cal_path = os.environ.get('RC_MAG_CAL_PATH') or str(project_root / 'mag_cal.json')
        if os.path.exists(mag_cal_path):
            try:
                sensor_reader.load_mag_cal(mag_cal_path)
                LOG.info('loaded mag calibration from %s', mag_cal_path)
            except Exception:
                LOG.exception('failed to load mag calibration from %s', mag_cal_path)
        else:
            LOG.debug('no mag calibration file at %s', mag_cal_path)
    except Exception:
        LOG.exception('error while attempting to auto-load mag calibration')
    ws_server = await websockets.serve(ws_handler, '0.0.0.0', WS_PORT)
    LOG.info('WebSocket server listening on ws://0.0.0.0:%d', WS_PORT)

    # start static http server in separate thread
    root = Path(__file__).resolve().parents[1]
    t = threading.Thread(target=start_http_server, args=(root,), daemon=True)
    t.start()

    try:
        tasks = [telemetry_broadcast(sensor_reader), mission_loop(sensor_reader)]
        # If gpsd watcher is applicable, run it too so we maintain a long-
        # running gpspipe process that updates sensor_reader cache.
        if use_hw and getattr(sensor_reader, '_use_gpsd', False):
            tasks.append(gpsd_watcher(sensor_reader))
        await asyncio.gather(*tasks)
    finally:
        ws_server.close()
        await ws_server.wait_closed()


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--hw', action='store_true', help='attempt to use real hardware')
    parser.add_argument('--log-file', help='path to write application logs (optional)')
    args = parser.parse_args()

    # allow env override
    log_file = args.log_file or os.environ.get('RC_LOGFILE')
    if log_file:
        setup_file_logging(log_file)

    try:
        asyncio.run(main_async(args.hw))
    except KeyboardInterrupt:
        LOG.info('shutting down')
