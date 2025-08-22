let ws = null;
let marker = null;
let map = L.map('map').setView([-6.2, 106.8166], 16);
console.log('init map container:', document.getElementById('map'));
const tileLayer = L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
    maxZoom: 19,
});
tileLayer.addTo(map);

// ensure Leaflet recomputes size after layout changes so tiles render
map.whenReady(() => { setTimeout(()=>{ try{ map.invalidateSize(); }catch(e){} }, 150); });
window.addEventListener('load', ()=> setTimeout(()=>{ try{ map.invalidateSize(); }catch(e){} }, 200));
window.addEventListener('resize', ()=> { try{ map.invalidateSize(); }catch(e){} });

// tile load/error handlers for better UX/debug
let _tileErrors = 0;
tileLayer.on('tileload', () => {
    const tele = document.getElementById('tele'); if (tele && tele.textContent && tele.textContent.startsWith('waiting')) tele.textContent = 'map tiles loaded';
    console.log('tile loaded'); if (tele) tele.textContent = 'map tiles loaded';
    // hide overlay if present
    try{ const ov = map.getContainer().querySelector('.map-overlay'); if (ov) ov.style.display = 'none'; }catch(e){}
});
tileLayer.on('tileerror', ()=>{
    _tileErrors += 1;
    const tele = document.getElementById('tele'); if (tele) tele.textContent = 'map tile error ('+_tileErrors+')';
    console.warn('tileerror', _tileErrors); if (tele) tele.textContent = 'map tile error ('+_tileErrors+')';
    // show overlay message
    try{
        let ov = map.getContainer().querySelector('.map-overlay');
        if (!ov) {
            ov = document.createElement('div');
            ov.className = 'map-overlay';
            ov.style.position = 'absolute';
            ov.style.left = '50%'; ov.style.top = '50%';
            ov.style.transform = 'translate(-50%, -50%)';
            ov.style.background = 'rgba(0,0,0,0.6)';
            ov.style.color = '#fff';
            ov.style.padding = '10px 14px';
            ov.style.borderRadius = '8px';
            ov.style.zIndex = 9999;
            ov.style.fontFamily = 'monospace';
            map.getContainer().appendChild(ov);
        }
        ov.textContent = 'Map tiles failed to load ('+_tileErrors+') — check network';
        ov.style.display = 'block';
    }catch(e){}
});

// create initial overlay indicating loading state
try{
    let ov0 = map.getContainer().querySelector('.map-overlay');
    if (!ov0){
        ov0 = document.createElement('div'); ov0.className='map-overlay';
        ov0.style.position='absolute'; ov0.style.left='50%'; ov0.style.top='50%'; ov0.style.transform='translate(-50%, -50%)';
        ov0.style.background='rgba(0,0,0,0.45)'; ov0.style.color='#fff'; ov0.style.padding='8px 12px'; ov0.style.borderRadius='8px';
        ov0.style.zIndex=9999; ov0.style.fontFamily='monospace'; ov0.textContent='Loading map tiles...'; map.getContainer().appendChild(ov0);
    }
}catch(e){}

// create a custom rotatable icon (SVG arrow/car)
function createCarIcon(yaw) {
        const svg = `
        <svg class="car-icon" viewBox="-20 -20 40 40" xmlns="http://www.w3.org/2000/svg">
            <g transform="rotate(${yaw})">
                <path d="M0 -16 L6 8 L0 4 L-6 8 Z" fill="#ff5722" stroke="#000" stroke-width="0.6"/>
                <circle r="3" cx="0" cy="6" fill="#222"/>
            </g>
        </svg>`;
        return L.divIcon({ html: svg, className: '', iconSize: [40,40], iconAnchor: [20,20] });
}

function updateHUD(yaw, pitch, roll){
        const elYaw = document.getElementById('hudYaw');
        const elPitch = document.getElementById('hudPitch');
        const elRoll = document.getElementById('hudRoll');
        if (elYaw) elYaw.textContent = (yaw===null||yaw===undefined)?'-':yaw.toFixed(1);
        if (elPitch) elPitch.textContent = (pitch===null||pitch===undefined)?'-':pitch.toFixed(1);
        if (elRoll) elRoll.textContent = (roll===null||roll===undefined)?'-':roll.toFixed(1);
        const hgroup = document.getElementById('hGroup');
        if (hgroup){
                const ty = Math.max(-30, Math.min(30, -pitch));
                const r = roll || 0;
                hgroup.setAttribute('transform', `translate(0,${ty}) rotate(${r})`);
        }
}

// smooth state for marker animation
let smooth = { lat: null, lon: null, yaw: null };
function lerp(a,b,t){ return a + (b-a)*t; }
function animateMarker(){
    if (marker && smooth.lat !== null){
        const cur = marker.getLatLng();
        const targetLat = smooth.lat; const targetLon = smooth.lon; const targetYaw = smooth.yaw;
        const newLat = lerp(cur.lat, targetLat, 0.2);
        const newLon = lerp(cur.lng, targetLon, 0.2);
        marker.setLatLng([newLat, newLon]);
        // small yaw smoothing by recreating icon with intermediate yaw
        const curYaw = marker._lastYaw || 0;
        const ny = lerp(curYaw, targetYaw, 0.25);
        marker.setIcon(createCarIcon(ny));
        marker._lastYaw = ny;
    }
    requestAnimationFrame(animateMarker);
}
requestAnimationFrame(animateMarker);

function updateTelemetryPanel(obj) {
    const tele = document.getElementById('tele');
    tele.textContent = JSON.stringify(obj, null, 2);
}

function connectWS() {
    const status = document.getElementById('status');
    const host = location.hostname || 'localhost';
    const url = 'ws://' + host + ':8765';
    ws = new WebSocket(url);
    ws.onopen = () => { status.textContent = 'connected'; };
    ws.onclose = () => { status.textContent = 'disconnected'; };
    ws.onerror = (e) => { status.textContent = 'error'; };
    ws.onmessage = (ev) => {
        try {
            const msg = JSON.parse(ev.data);
            if (msg.type === 'telemetry') {
                updateTelemetryPanel(msg);
                // populate pretty telemetry
                try{
                    const set = (id, v) => { const el = document.getElementById(id); if (el) el.textContent = v===undefined||v===null?'-':v; };
                    set('val_yaw', msg.yaw);
                    set('val_pitch', msg.pitch);
                    set('val_roll', msg.roll);
                    set('val_lat', msg.lat);
                    set('val_lon', msg.lon);
                    set('val_speed', msg.speed_m_s);
                    set('val_batt', msg.battery_v);
                    set('val_hdop', msg.hdop);
                    set('val_has_mpu', msg.has_mpu? 'MPU' : '');
                    set('val_has_mag', msg.has_mag? 'MAG' : '');
                }catch(e){}
                            const lat = msg.lat, lon = msg.lon;
                            const yaw = (msg.yaw!==undefined && msg.yaw!==null)? msg.yaw : 0;
                            const pitch = (msg.pitch!==undefined && msg.pitch!==null)? msg.pitch : 0;
                            const roll = (msg.roll!==undefined && msg.roll!==null)? msg.roll : 0;
                if (lat && lon) {
                    if (!marker) {
                        marker = L.marker([lat, lon], {icon: createCarIcon(yaw)}).addTo(map);
                    }
                    // update smooth target
                    smooth.lat = lat; smooth.lon = lon; smooth.yaw = yaw;
                    // pan map gradually
                    map.panTo([lat, lon]);
                }
                updateHUD(yaw, pitch, roll);
                // update IMU status indicators (provided by sensors.py)
                try {
                    const elHasMpu = document.getElementById('stHasMpu');
                    const elHasMag = document.getElementById('stHasMag');
                    const elAccel = document.getElementById('stAccel');
                    const elGyro = document.getElementById('stGyro');
                    const elMag = document.getElementById('stMag');
                    if (elHasMpu) elHasMpu.textContent = (msg.has_mpu? 'OK':'NO');
                    if (elHasMag) elHasMag.textContent = (msg.has_mag? 'OK':'NO');
                    if (elAccel) elAccel.textContent = (msg.accel_present? 'OK':'NO');
                    if (elGyro) elGyro.textContent = (msg.gyro_present? 'OK':'NO');
                    if (elMag) elMag.textContent = (msg.mag_present? 'OK':'NO');
                    // colorize
                    const setColor = (el, ok) => { if (!el) return; el.style.color = ok ? '#8be08b' : '#ff8888'; };
                    setColor(elHasMpu, !!msg.has_mpu);
                    setColor(elHasMag, !!msg.has_mag);
                    setColor(elAccel, !!msg.accel_present);
                    setColor(elGyro, !!msg.gyro_present);
                    setColor(elMag, !!msg.mag_present);
                } catch (e) { console.error('failed to set IMU status', e); }
                // rotate compass needle
                const needle = document.getElementById('compassNeedle');
                if (needle){ needle.setAttribute('transform', `rotate(${yaw})`); }
                // draw direction to current waypoint if available
                try{
                    const current = document.getElementById('currentWp').textContent;
                    if (mission.length && current !== '-'){
                        const idx = current.startsWith('wp') ? mission.findIndex(w=>w.id===current) : parseInt(current)-1;
                        const wp = mission[idx>=0?idx:0];
                        if (wp){
                            // draw a temporary polyline from vehicle to wp
                            if (window._dirLine) map.removeLayer(window._dirLine);
                            window._dirLine = L.polyline([[lat,lon],[wp.lat,wp.lon]], {color:'red', dashArray:'4,6'}).addTo(map);
                            if (window._wpDirMarker) map.removeLayer(window._wpDirMarker);
                            // arrow marker at target
                            window._wpDirMarker = L.marker([wp.lat, wp.lon], {icon: L.divIcon({html: '<svg width="24" height="24" viewBox="-12 -12 24 24"><path d="M0 -8 L5 6 L0 2 L-5 6 Z" fill="#c00"/></svg>', className:''})}).addTo(map);
                        }
                    } else {
                        if (window._dirLine) { map.removeLayer(window._dirLine); window._dirLine = null; }
                        if (window._wpDirMarker) { map.removeLayer(window._wpDirMarker); window._wpDirMarker = null; }
                    }
                }catch(e){/* ignore */}
                // battery and hdop
                const hb = document.getElementById('hudBattery'); if (hb) hb.textContent = (msg.battery_v!==undefined)?msg.battery_v: '-';
                const hd = document.getElementById('hudHdop'); if (hd) hd.textContent = (msg.hdop!==undefined)?msg.hdop: '-';
            }
            // mag calibration progress messages
            if (msg.type === 'mag_cal_progress') {
                const s = document.getElementById('calMagStatus');
                if (s) s.textContent = 'progress: ' + (msg.progress||0) + '%';
            }
            if (msg.type === 'mag_cal_done') {
                const s = document.getElementById('calMagStatus');
                if (s) s.textContent = 'done';
                alert('mag calibration complete');
            }
            // wifi connect progress
            if (msg.type === 'wifi_connect_progress') {
                const s = document.getElementById('rcConnStatus');
                if (s) s.textContent = 'connecting... ' + (msg.progress || 0) + '%';
            }
            if (msg.type === 'wifi_connect_done') {
                const s = document.getElementById('rcConnStatus');
                if (s) {
                    const res = msg.result || {};
                    if (res.ok) s.textContent = 'connected';
                    else s.textContent = 'failed: ' + (res.error || 'no response');
                }
                // show verbose log in an alert for now
                if (msg.result && msg.result.log) {
                    console.log('wifi connect log:', msg.result.log);
                }
            }
            // interface list reply
            if (msg.type === 'iface_list') {
                const s = document.getElementById('rcConnStatus'); if (s) s.textContent = 'interfaces detected';
                const sel = document.getElementById('rcIface');
                if (sel) {
                    // clear existing
                    sel.innerHTML = '';
                    const ifaces = (msg.ifaces || []);
                    // prefer wireless+usb first
                    ifaces.sort((a,b)=>{ const wa = (a.wireless?1:0)+(a.usb?1:0); const wb = (b.wireless?1:0)+(b.usb?1:0); return wb - wa; });
                    ifaces.forEach(i=>{
                        const opt = document.createElement('option');
                        opt.value = i.name;
                        let label = i.name + ' (' + i.state + ')';
                        const flags = [];
                        if (i.wireless) flags.push('wireless');
                        if (i.usb) flags.push('usb');
                        if (flags.length) label += ' ' + flags.join(',');
                        opt.textContent = label;
                        sel.appendChild(opt);
                    });
                }
            }
        } catch (err) {
            console.error('invalid ws msg', err);
        }
    }
}

document.getElementById('btnConnect').addEventListener('click', () => {
    if (!ws || ws.readyState !== WebSocket.OPEN) connectWS();
    else ws.close();
});

// debug toggle for raw JSON
const dbgToggle = document.getElementById('btnToggleDebug');
if (dbgToggle) dbgToggle.addEventListener('click', ()=>{
    const pre = document.getElementById('tele');
    const pretty = document.getElementById('telePretty');
    if (!pre || !pretty) return;
    if (pre.style.display === 'none') { pre.style.display='block'; pretty.style.display='none'; dbgToggle.textContent='Hide JSON'; }
    else { pre.style.display='none'; pretty.style.display='block'; dbgToggle.textContent='Show JSON'; }
});

// sidebar collapse/expand
const sbToggle = document.getElementById('btnToggleSidebar');
if (sbToggle) {
    const container = document.querySelector('.container');
    sbToggle.addEventListener('click', ()=>{
        if (!container) return;
        const collapsed = container.classList.toggle('sidebar-collapsed');
        sbToggle.textContent = collapsed ? '»' : '«';
        // after the CSS transition completes, make Leaflet recompute
        setTimeout(()=>{ try{ if (typeof map !== 'undefined' && map) map.invalidateSize(); }catch(e){} }, 300);
    });
}

// Connect to RC via backend (requests rc_brain to configure USB wifi iface)
const btnConnectRc = document.getElementById('btnConnectRc');
if (btnConnectRc) btnConnectRc.addEventListener('click', ()=>{
    const iface = document.getElementById('rcIface').value || 'wlan1';
    const ssid = document.getElementById('rcSsid').value || 'ESP-RC';
    const psk = document.getElementById('rcPsk').value || '';
    const rcIp = document.getElementById('rcIp').value || '192.168.4.1';
    const brainIp = document.getElementById('brainIp').value || '192.168.4.200';
    const s = document.getElementById('rcConnStatus'); if (s) s.textContent = 'starting...';
    if (!ws || ws.readyState !== WebSocket.OPEN) {
        // connect first, then send once open
        connectWS();
        // wait for ws open, then send
        const to = setInterval(()=>{
            if (ws && ws.readyState === WebSocket.OPEN) {
                clearInterval(to);
                ws.send(JSON.stringify({type:'connect_rc_wifi', iface, ssid, psk, rc_ip: rcIp, brain_ip: brainIp}));
            }
        }, 200);
    } else {
        ws.send(JSON.stringify({type:'connect_rc_wifi', iface, ssid, psk, rc_ip: rcIp, brain_ip: brainIp}));
    }
});

const btnDisconnectRc = document.getElementById('btnDisconnectRc');
if (btnDisconnectRc) btnDisconnectRc.addEventListener('click', ()=>{
    // best-effort: request backend to bring interface down
    const iface = document.getElementById('rcIface').value || 'wlan1';
    if (ws && ws.readyState === WebSocket.OPEN) {
        ws.send(JSON.stringify({type:'disconnect_rc_wifi', iface}));
    }
    const s = document.getElementById('rcConnStatus'); if (s) s.textContent = 'disconnected';
});

// detect network interfaces via backend
const btnDetectIface = document.getElementById('btnDetectIface');
if (btnDetectIface) btnDetectIface.addEventListener('click', ()=>{
    const s = document.getElementById('rcConnStatus'); if (s) s.textContent = 'detecting interfaces...';
    if (ws && ws.readyState === WebSocket.OPEN) {
        ws.send(JSON.stringify({type: 'list_net_ifaces'}));
    } else {
        // ensure connected then request
        connectWS();
        const to = setInterval(()=>{
            if (ws && ws.readyState === WebSocket.OPEN) { clearInterval(to); ws.send(JSON.stringify({type:'list_net_ifaces'})); }
        }, 200);
    }
}
);

// handle iface_list message (populates select)
// appended earlier in onmessage handler: it will catch type 'iface_list' and set options

// Mission editor
let mission = [];
let wpMarkers = [];
let wpLine = L.polyline([], {color: 'blue'}).addTo(map);
let currentWpIdx = -1;

function refreshWpList() {
    const list = document.getElementById('wpList');
    list.innerHTML = '';
    mission.forEach((wp, i) => {
        const li = document.createElement('li');
    li.textContent = `${wp.id || i+1}: ${wp.lat.toFixed(6)}, ${wp.lon.toFixed(6)} `;
    const speedInp = document.createElement('input'); speedInp.type='number'; speedInp.step='0.1'; speedInp.value = wp.speed||0.6; speedInp.style.width='60px';
    const apprInp = document.createElement('input'); apprInp.type='number'; apprInp.step='0.1'; apprInp.value = wp.approach_radius||2.0; apprInp.style.width='60px';
    speedInp.addEventListener('change', ()=>{ wp.speed = parseFloat(speedInp.value); });
    apprInp.addEventListener('change', ()=>{ wp.approach_radius = parseFloat(apprInp.value); });
        const up = document.createElement('button'); up.textContent = '↑';
        const down = document.createElement('button'); down.textContent = '↓';
        const del = document.createElement('button'); del.textContent = 'Del';
        [up, down, del].forEach(b=> b.style.marginLeft = '6px');
        up.addEventListener('click', ()=>{
            if (i===0) return; [mission[i-1], mission[i]] = [mission[i], mission[i-1]]; const m = wpMarkers[i-1]; wpMarkers[i-1]=wpMarkers[i]; wpMarkers[i]=m; wpLine.setLatLngs(mission.map(m=>[m.lat,m.lon])); refreshWpList();
        });
        down.addEventListener('click', ()=>{
            if (i===mission.length-1) return; [mission[i+1], mission[i]] = [mission[i], mission[i+1]]; const m = wpMarkers[i+1]; wpMarkers[i+1]=wpMarkers[i]; wpMarkers[i]=m; wpLine.setLatLngs(mission.map(m=>[m.lat,m.lon])); refreshWpList();
        });
        del.addEventListener('click', () => {
            mission.splice(i,1);
            map.removeLayer(wpMarkers[i]);
            wpMarkers.splice(i,1);
            wpLine.setLatLngs(mission.map(m=>[m.lat,m.lon]));
            refreshWpList();
        });
        li.appendChild(up); li.appendChild(down); li.appendChild(del);
    li.appendChild(document.createTextNode(' speed:')); li.appendChild(speedInp);
    li.appendChild(document.createTextNode(' approach:')); li.appendChild(apprInp);
        list.appendChild(li);
    });
}

map.on('click', function(e){
    const lat = e.latlng.lat; const lon = e.latlng.lng;
    const wp = { id: 'wp' + (mission.length+1), lat: lat, lon: lon, speed: 0.6, approach_radius: 2.0 };
    mission.push(wp);
    const m = L.marker([lat, lon], {draggable: true}).addTo(map).bindPopup(wp.id);
    m.on('dragend', function(ev){
        const p = ev.target.getLatLng();
        const idx = wpMarkers.indexOf(ev.target);
        if (idx>=0) { mission[idx].lat = p.lat; mission[idx].lon = p.lng; wpLine.setLatLngs(mission.map(m=>[m.lat,m.lon])); refreshWpList(); }
    });
    wpMarkers.push(m);
    wpLine.setLatLngs(mission.map(m=>[m.lat,m.lon]));
    refreshWpList();
});

// right-click to insert waypoint between nearest segment
map.on('contextmenu', function(e){
    if (!mission.length) { map.fire('click', e); return; }
    // find nearest segment
    let bestIdx = mission.length;
    let bestD = Infinity;
    for (let i=0;i<mission.length-1;i++){
        const a = mission[i]; const b = mission[i+1];
        // compute distance to segment in lat/lon euclid approx
        const x0 = e.latlng.lat, y0 = e.latlng.lng;
        const x1 = a.lat, y1 = a.lon; const x2 = b.lat, y2 = b.lon;
        const dx = x2-x1, dy = y2-y1;
        const t = ((x0-x1)*dx + (y0-y1)*dy) / (dx*dx+dy*dy);
        const tt = Math.max(0, Math.min(1,t));
        const cx = x1 + tt*dx, cy = y1 + tt*dy;
        const d = Math.hypot(cx-x0, cy-y0);
        if (d < bestD) { bestD = d; bestIdx = i+1; }
    }
    const lat = e.latlng.lat; const lon = e.latlng.lng;
    const wp = { id: 'wp' + (mission.length+1), lat: lat, lon: lon, speed: 0.6, approach_radius: 2.0 };
    mission.splice(bestIdx,0,wp);
    const m = L.marker([lat, lon], {draggable: true}).addTo(map).bindPopup(wp.id);
    m.on('dragend', function(ev){ const p = ev.target.getLatLng(); const idx = wpMarkers.indexOf(ev.target); if (idx>=0) { mission[idx].lat = p.lat; mission[idx].lon = p.lng; wpLine.setLatLngs(mission.map(m=>[m.lat,m.lon])); refreshWpList(); } });
    wpMarkers.splice(bestIdx,0,m);
    wpLine.setLatLngs(mission.map(m=>[m.lat,m.lon]));
    refreshWpList();
});

document.getElementById('btnClear').addEventListener('click', ()=>{
    mission = [];
    wpMarkers.forEach(m=>map.removeLayer(m)); wpMarkers = [];
    wpLine.setLatLngs([]);
    refreshWpList();
});

// colorize mission buttons
['btnUpload','btnStart','btnStop','btnClear','btnSave','btnLoad','btnExportJson','btnImportJson','btnExportGpx','btnCalMag'].forEach(id=>{
    const el = document.getElementById(id); if (!el) return;
    if (id === 'btnStart') el.className='btn btn-success';
    else if (id === 'btnStop') el.className='btn btn-danger';
    else if (id === 'btnCalMag') el.className='btn btn-warning';
    else el.className='btn btn-primary';
});

document.getElementById('btnSave').addEventListener('click', ()=>{
    localStorage.setItem('rc_mission', JSON.stringify(mission));
    alert('mission saved to localStorage');
});

document.getElementById('btnLoad').addEventListener('click', ()=>{
    const s = localStorage.getItem('rc_mission');
    if (!s) { alert('no saved mission'); return; }
    try {
        const m = JSON.parse(s);
        // clear existing
        mission = m;
        wpMarkers.forEach(mm=>map.removeLayer(mm)); wpMarkers = [];
        mission.forEach((wp)=>{ const marker = L.marker([wp.lat, wp.lon], {draggable:true}).addTo(map).bindPopup(wp.id); marker.on('dragend', function(ev){ const p = ev.target.getLatLng(); const idx = wpMarkers.indexOf(ev.target); if (idx>=0) { mission[idx].lat = p.lat; mission[idx].lon = p.lng; wpLine.setLatLngs(mission.map(m=>[m.lat,m.lon])); refreshWpList(); } }); wpMarkers.push(marker); });
        wpLine.setLatLngs(mission.map(m=>[m.lat,m.lon]));
        refreshWpList();
    } catch (e) { alert('failed to load'); }
});

document.getElementById('btnExportJson').addEventListener('click', ()=>{
    const data = JSON.stringify(mission, null, 2);
    const blob = new Blob([data], {type:'application/json'});
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a'); a.href = url; a.download = 'mission.json'; a.click(); URL.revokeObjectURL(url);
});

document.getElementById('btnImportJson').addEventListener('click', ()=>{
    document.getElementById('importFile').click();
});

document.getElementById('importFile').addEventListener('change', function(ev){
    const f = ev.target.files[0]; if (!f) return; const r = new FileReader(); r.onload = function(){ try{ const m = JSON.parse(r.result); mission = m; wpMarkers.forEach(mm=>map.removeLayer(mm)); wpMarkers = []; mission.forEach((wp)=>{ const marker = L.marker([wp.lat, wp.lon], {draggable:true}).addTo(map).bindPopup(wp.id); marker.on('dragend', function(ev){ const p = ev.target.getLatLng(); const idx = wpMarkers.indexOf(ev.target); if (idx>=0) { mission[idx].lat = p.lat; mission[idx].lon = p.lng; wpLine.setLatLngs(mission.map(m=>[m.lat,m.lon])); refreshWpList(); } }); wpMarkers.push(marker); }); wpLine.setLatLngs(mission.map(m=>[m.lat,m.lon])); refreshWpList(); } catch(e){ alert('invalid json'); } }; r.readAsText(f);
});

document.getElementById('btnExportGpx').addEventListener('click', ()=>{
    // very small GPX generator
    let gpx = '<?xml version="1.0" encoding="UTF-8"?>\n<gpx version="1.1" creator="rc-brain">\n<trk><name>mission</name><trkseg>\n';
    mission.forEach(wp=>{ gpx += `<trkpt lat="${wp.lat}" lon="${wp.lon}"><name>${wp.id}</name></trkpt>\n`; });
    gpx += '</trkseg></trk>\n</gpx>';
    const blob = new Blob([gpx], {type:'application/gpx+xml'});
    const url = URL.createObjectURL(blob); const a=document.createElement('a'); a.href=url; a.download='mission.gpx'; a.click(); URL.revokeObjectURL(url);
});

function highlightCurrentWp(idx){
    currentWpIdx = idx;
    document.getElementById('currentWp').textContent = idx>=0 ? (mission[idx].id || idx+1) : '-';
    wpMarkers.forEach((m,i)=>{
        if (i===idx) m.setIcon(L.icon({iconUrl: 'https://unpkg.com/leaflet@1.9.4/dist/images/marker-icon.png'}));
        else m.setIcon(L.icon({iconUrl: 'https://unpkg.com/leaflet@1.9.4/dist/images/marker-icon.png'}));
    });
}

// update current waypoint from telemetry proximity
function checkTelemetryForCurrentWp(msg){
    if (!mission.length) return;
    if (!msg.lat || !msg.lon) return;
    let closestIdx = -1; let closestD = Infinity;
    mission.forEach((wp,i)=>{ const d = Math.hypot(wp.lat - msg.lat, wp.lon - msg.lon); if (d < closestD) { closestD = d; closestIdx = i; } });
    // threshold in degrees roughly ~0.00005 ~5m
    if (closestD < 0.00005) highlightCurrentWp(closestIdx);
}

document.getElementById('btnUpload').addEventListener('click', ()=>{
    if (!ws || ws.readyState !== WebSocket.OPEN) { alert('WS not connected'); return; }
    ws.send(JSON.stringify({ type: 'mission_upload', mission: mission }));
    alert('mission uploaded ('+mission.length+' wps)');
});

document.getElementById('btnStart').addEventListener('click', ()=>{
    if (!ws || ws.readyState !== WebSocket.OPEN) { alert('WS not connected'); return; }
    ws.send(JSON.stringify({ type: 'start_mission' }));
});

document.getElementById('btnStop').addEventListener('click', ()=>{
    if (!ws || ws.readyState !== WebSocket.OPEN) { alert('WS not connected'); return; }
    ws.send(JSON.stringify({ type: 'stop_mission' }));
});

document.getElementById('btnCalMag').addEventListener('click', ()=>{
    if (!ws || ws.readyState !== WebSocket.OPEN) { alert('WS not connected'); return; }
    const status = document.getElementById('calMagStatus');
    if (status) status.textContent = 'starting...';
    ws.send(JSON.stringify({ type: 'mag_cal_start', duration: 20 }));
});
