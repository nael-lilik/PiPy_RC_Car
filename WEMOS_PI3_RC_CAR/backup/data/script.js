let ws;
const MAX_PWM = 1023;
const REV_LIMIT = 0.30;   // mundur maksimal 30%
const DEADZONE = 0.04;    // deadzone kecil agar stick di tengah tidak “bocor”
let useGyro = false;
let channels = Array(8).fill(0);

// --- WebSocket ---
function connectWS() {
  ws = new WebSocket(`ws://${location.host}/ws`);
  ws.onopen = () => { setWsDot(true); };
  ws.onclose = () => { setWsDot(false); setTimeout(connectWS, 1200); };
  ws.onmessage = (ev) => {
    try {
      const msg = JSON.parse(ev.data);
      if (msg.t === "pong" && typeof msg.ts === "number") {
        const rtt = Date.now() - msg.ts;
        updatePing(rtt);
      }
    } catch(e) { /* ignore */ }
  };
}
connectWS();

function setWsDot(connected){
  const d = document.getElementById("wsDot");
  d.style.background = connected ? "lime" : "red";
  d.style.boxShadow = connected ? "0 0 6px rgba(0,255,0,.6)" : "0 0 6px rgba(255,0,0,.6)";
}

function sendControl(ch, val){
  const v = Math.max(0, Math.min(MAX_PWM, val|0));
  channels[ch] = v;
  if (ws && ws.readyState === 1) {
    ws.send(JSON.stringify({ t:"control", ch, val:v }));
  }
  updateBar(ch, v);
}

// --- Ping ---
function updatePing(rtt){
  const bar = document.getElementById("pingBar");
  // 0ms → 100%, 200ms+ → 10%
  const pct = Math.max(10, 100 - Math.min(200, rtt)) ;
  bar.style.height = pct + "%";
  bar.style.background = rtt < 80 ? "limegreen" : (rtt < 150 ? "gold" : "crimson");
}
setInterval(()=>{
  if (ws && ws.readyState === 1) ws.send(JSON.stringify({ t:"ping", ts: Date.now() }));
}, 1000);

// --- Bars ---
function updateBar(ch, val){
  const bar = document.getElementById("bar"+ch);
  const span = document.getElementById("val"+ch);
  if (bar) {
    const pct = (val / MAX_PWM) * 100;
    bar.style.width = pct + "%";
    bar.style.background = pct < 30 ? "limegreen" : (pct < 70 ? "gold" : "crimson");
  }
  if (span) span.textContent = val;
}

// --- Utils ---
function clamp(n, min, max){ return Math.max(min, Math.min(max, n)); }
function applyDeadzone(v){ return Math.abs(v) < DEADZONE ? 0 : v; }

// === Joystick Steering (CH0 kiri, CH1 kanan) – multi-touch safe ===
function setupSteering(joyId, stickId){
  const joy = document.getElementById(joyId);
  const stick = document.getElementById(stickId);
  let rect = joy.getBoundingClientRect();
  let activeId = null;

  const moveFromTouch = (touch) => {
    const x = touch.clientX;
    const nx = clamp((x - rect.left - rect.width/2) / (rect.width/2), -1, 1);
    const nxDz = applyDeadzone(nx);

    // visual
    stick.style.left = `${50 + nxDz * 40}%`;
    stick.style.top = "50%";

    // output
    if (nxDz < 0) { // kiri
      sendControl(0, Math.round(-nxDz * MAX_PWM));
      sendControl(1, 0);
    } else {        // kanan
      sendControl(1, Math.round(nxDz * MAX_PWM));
      sendControl(0, 0);
    }
  };

  joy.addEventListener("touchstart", (e) => {
    if (activeId !== null) return;
    rect = joy.getBoundingClientRect();
    const t = e.changedTouches[0];
    activeId = t.identifier;
    moveFromTouch(t);
  }, {passive:false});

  joy.addEventListener("touchmove", (e) => {
    for (const t of e.changedTouches) {
      if (t.identifier === activeId) {
        e.preventDefault();
        moveFromTouch(t);
      }
    }
  }, {passive:false});

  const endHandler = () => {
    activeId = null;
    stick.style.left = "50%";
    sendControl(0, 0);
    sendControl(1, 0);
  };

  joy.addEventListener("touchend", (e)=>{ for(const t of e.changedTouches){ if(t.identifier===activeId) endHandler(); }}, {passive:false});
  joy.addEventListener("touchcancel", (e)=>{ for(const t of e.changedTouches){ if(t.identifier===activeId) endHandler(); }}, {passive:false});
}

// === Joystick Throttle (CH2 maju, CH3 mundur) – multi-touch safe ===
function setupThrottle(joyId, stickId){
  const joy = document.getElementById(joyId);
  const stick = document.getElementById(stickId);
  let rect = joy.getBoundingClientRect();
  let activeId = null;

  const moveFromTouch = (touch) => {
    const y = touch.clientY;
    const ny = clamp((y - rect.top - rect.height/2) / (rect.height/2), -1, 1);
    const nyDz = applyDeadzone(ny);

    // visual
    stick.style.top = `${50 + nyDz * 40}%`;
    stick.style.left = "50%";

    // output
    if (nyDz < 0) { // ke atas = maju
      sendControl(2, Math.round(-nyDz * MAX_PWM));
      sendControl(3, 0);
    } else {        // ke bawah = mundur (dibatasi 30%)
      sendControl(3, Math.round(nyDz * MAX_PWM * REV_LIMIT));
      sendControl(2, 0);
    }
  };

  joy.addEventListener("touchstart", (e) => {
    if (activeId !== null) return;
    rect = joy.getBoundingClientRect();
    const t = e.changedTouches[0];
    activeId = t.identifier;
    moveFromTouch(t);
  }, {passive:false});

  joy.addEventListener("touchmove", (e) => {
    for (const t of e.changedTouches) {
      if (t.identifier === activeId) {
        e.preventDefault();
        moveFromTouch(t);
      }
    }
  }, {passive:false});

  const endHandler = () => {
    activeId = null;
    stick.style.top = "50%";
    sendControl(2, 0);
    sendControl(3, 0);
  };

  joy.addEventListener("touchend", (e)=>{ for(const t of e.changedTouches){ if(t.identifier===activeId) endHandler(); }}, {passive:false});
  joy.addEventListener("touchcancel", (e)=>{ for(const t of e.changedTouches){ if(t.identifier===activeId) endHandler(); }}, {passive:false});
}

// Inisialisasi joystick
setupSteering("joySteer","stickSteer");
setupThrottle("joyThrottle","stickThrottle");

// Extra controls CH4–CH7
document.getElementById("ch4").oninput = (e)=> sendControl(4, +e.target.value);
document.getElementById("ch5").oninput = (e)=> sendControl(5, +e.target.value);
document.getElementById("ch6").onchange = (e)=> sendControl(6, e.target.checked?1023:0);
document.getElementById("ch7").onchange = (e)=> sendControl(7, e.target.checked?1023:0);

// Modes
document.getElementById("btnJoy").onclick = ()=>{ useGyro=false; setActive("btnJoy"); };
document.getElementById("btnGyro").onclick = ()=>{ useGyro=true;  setActive("btnGyro"); };
document.getElementById("centerBtn").onclick = ()=>{
  [0,1,2,3,4,5,6,7].forEach(ch=>sendControl(ch,0));
  // reset posisi visual stick
  document.getElementById("stickSteer").style.left = "50%";
  document.getElementById("stickThrottle").style.top = "50%";
};

function setActive(id){
  document.querySelectorAll("#modes button").forEach(b=>b.classList.remove("active"));
  document.getElementById(id).classList.add("active");
}

// Gyro untuk steering (CH0/CH1 saja)
window.addEventListener("deviceorientation", e=>{
  if (!useGyro) return;
  const gamma = (e.gamma ?? 0); // -90..90
  let nx = clamp(gamma / 45, -1, 1);
  nx = applyDeadzone(nx);
  if (nx < 0) { sendControl(0, Math.round(-nx*MAX_PWM)); sendControl(1, 0); }
  else       { sendControl(1, Math.round(nx*MAX_PWM));  sendControl(0, 0); }
}, {passive:true});

// Fullscreen
document.getElementById("fsBtn").onclick = ()=>{
  if (!document.fullscreenElement) document.documentElement.requestFullscreen();
  else document.exitFullscreen();
};
