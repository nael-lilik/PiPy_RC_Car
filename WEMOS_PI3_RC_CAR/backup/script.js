let ws;
const MAX_PWM = 1023;
const DEADZONE = 0.05;
let useGyro = false;
let gyroSensitivity = 45;
let channels = [0,0,0,0,0,0,0,0];

// === WebSocket connect ===
function connectWS() {
  ws = new WebSocket("ws://" + location.host + "/ws");

  ws.onopen = () => {
    document.getElementById("wsDot").style.background = "lime";
    startPing();
  };

  ws.onclose = () => {
    document.getElementById("wsDot").style.background = "red";
    setTimeout(connectWS, 1000);
  };

  ws.onmessage = (e) => {
    try {
      let msg = JSON.parse(e.data);
      if (msg.t === "pong") {
        let now = Date.now();
        let rtt = now - msg.ts;
        updatePing(rtt);
      }
    } catch(err) {
      console.log("WS msg:", e.data);
    }
  };
}
connectWS();

// === Ping monitor ===
let pingTimer;
function startPing(){
  clearInterval(pingTimer);
  pingTimer = setInterval(()=>{
    if(ws && ws.readyState===1){
      ws.send(JSON.stringify({ t:"ping", ts: Date.now() }));
    }
  }, 1000);
}
function updatePing(rtt){
  let el = document.getElementById("pingBar");
  let pct = Math.min(100, rtt);
  el.style.height = pct + "%";
  if (rtt < 80) el.style.background = "limegreen";
  else if (rtt < 150) el.style.background = "yellow";
  else el.style.background = "red";
}

// === Kirim control/mode ===
function sendControl(ch, val) {
  channels[ch] = Math.max(0, Math.min(MAX_PWM, val|0));
  if (ws && ws.readyState === 1) {
    ws.send(JSON.stringify({ t:"control", ch: ch, val: channels[ch] }));
  }
  updateBar(ch, channels[ch]);
}
function sendMode(ch, mode) {
  if (ws && ws.readyState === 1) {
    ws.send(JSON.stringify({ t:"mode", ch: ch, mode: mode }));
  }
}

// === update bar horizontal ===
function updateBar(ch, val) {
  const el = document.getElementById("bar" + ch);
  const num = document.getElementById("val" + ch);
  if (!el || !num) return;
  let pct = Math.min(100, Math.abs(val) / 1023 * 100);
  el.style.width = pct + "%";
  if (pct < 30) el.style.background = "limegreen";
  else if (pct < 70) el.style.background = "yellow";
  else el.style.background = "red";
  num.innerText = val;
}

// === Deadzone ===
function applyDeadzone(v) {
  if (Math.abs(v) < DEADZONE) return 0;
  return v;
}

// === joystick setup ===
function setupJoystick(joyId, stickId, isHorizontal, ch1, ch2) {
  const joy = document.getElementById(joyId);
  const stick = document.getElementById(stickId);
  let activeId = null;

  function moveTouch(e) {
    for (let t of e.changedTouches) {
      if (activeId !== t.identifier) continue;
      const rect = joy.getBoundingClientRect();
      let nx = (t.clientX - rect.left) / rect.width * 2 - 1;
      let ny = (t.clientY - rect.top) / rect.height * 2 - 1;
      nx = Math.max(-1, Math.min(1, nx));
      ny = Math.max(-1, Math.min(1, ny));

      if (isHorizontal) { // steering
        nx = applyDeadzone(nx);
        stick.style.left = ((nx + 1) / 2 * 100) + "%"; 
        stick.style.top = "50%";
        const pwm = Math.round(nx * MAX_PWM);
        if (pwm >= 0) { sendControl(ch1, 0); sendControl(ch2, pwm); }
        else { sendControl(ch1, -pwm); sendControl(ch2, 0); }

      } else { // throttle
        ny = applyDeadzone(ny);
        stick.style.top = ((ny + 1) / 2 * 100) + "%"; 
        stick.style.left = "50%";
        const raw = Math.round(-ny * MAX_PWM);
        if (raw >= 0) { 
          sendControl(ch1, raw); sendControl(ch2, 0); 
        } else {
          const limited = Math.round(Math.abs(raw) * 0.30); // throttle mundur max 30%
          sendControl(ch1, 0); sendControl(ch2, limited);
        }
      }
    }
  }

  joy.addEventListener("touchstart", e => {
    if (activeId === null) { activeId = e.changedTouches[0].identifier; moveTouch(e); }
  });
  joy.addEventListener("touchmove", moveTouch);
  joy.addEventListener("touchend", e => {
    for (let t of e.changedTouches) {
      if (t.identifier === activeId) {
        activeId = null;
        stick.style.left = "50%"; stick.style.top = "50%";
        sendControl(ch1, 0); sendControl(ch2, 0);
      }
    }
  });
}

// === setup joystick ===
setupJoystick("joySteer", "stickSteer", true, 0, 1);
setupJoystick("joyThrottle", "stickThrottle", false, 2, 3);

// === Gyro steering ===
document.getElementById("btnJoy").onclick = () => {
  useGyro = false;
  document.getElementById("btnJoy").classList.add("active");
  document.getElementById("btnGyro").classList.remove("active");
};
document.getElementById("btnGyro").onclick = () => {
  useGyro = true;
  document.getElementById("btnGyro").classList.add("active");
  document.getElementById("btnJoy").classList.remove("active");
};

window.addEventListener("deviceorientation", e => {
  if (!useGyro) return;
  let nx = (e.gamma || 0) / (gyroSensitivity || 45);
  nx = Math.max(-1, Math.min(1, nx));
  nx = applyDeadzone(nx);
  const pwm = Math.round(nx * MAX_PWM);
  if (pwm >= 0) { sendControl(0, 0); sendControl(1, pwm); }
  else { sendControl(0, -pwm); sendControl(1, 0); }
}, true);

// === Buttons ===
document.getElementById("centerBtn").onclick = () => {
  for(let i=0;i<8;i++){ sendControl(i,0); }
};
document.getElementById("fsBtn").onclick = () => {
  if (!document.fullscreenElement) { document.documentElement.requestFullscreen(); }
  else { document.exitFullscreen(); }
};
