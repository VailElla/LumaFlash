/* Relative encoder shared by practice and the wireless bench. No inertia or repeats on release. */
const Rotary = (() => {
  "use strict";
  const pitch = 2 * Math.PI / 24;
  const turnKeys = {ArrowLeft:-1,ArrowDown:-1,ArrowRight:1,ArrowUp:1};
  const supported = keys => keys?.includes("left") && keys.includes("right");

  function angularChange(from, to) {
    const difference = to - from;
    return Math.atan2(Math.sin(difference), Math.cos(difference));
  }

  class ScrollSteps {
    sum = 0;
    last = -Infinity;
    read({deltaX,deltaY,deltaMode,timeStamp}) {
      const value = Math.abs(deltaX) > Math.abs(deltaY) ? deltaX : -deltaY;
      if (!value) return 0;
      if (timeStamp - this.last > 180 || this.sum * value < 0) this.sum = 0;
      this.last = timeStamp;
      if (deltaMode !== 0 || Math.abs(value) >= 80) {
        this.sum = 0;
        return Math.sign(value);
      }
      this.sum += value;
      const steps = Math.trunc(this.sum / 26);
      this.sum -= steps * 26;
      return steps || 0;
    }
  }

  // Pressing the centre and dragging is a linear adjustment. The rim follows the
  // pointer angle. A straight movement past the rim can keep turning indefinitely.
  class DragSteps {
    moved = false;
    rest = 0;
    speed = 0;
    lastStep = 0;
    constructor(x,y,width,time) {
      this.lastTime = time;
      this.unit = width / 80;
      this.start = this.previous = {x,y,r:Math.hypot(x,y)};
      this.center = this.start.r < 22 * this.unit;
    }
    move(x,y,fine = false,time) {
      const p = this.previous;
      const dx = x-p.x, dy = y-p.y, length = Math.hypot(dx,dy);
      if (!length || !this.moved && length < Math.max(3,3.8*this.unit)) return 0;
      const r = Math.hypot(x,y);
      const radial = Math.abs(r-p.r)/length;
      if (!this.moved) {
        // The first movement establishes intent. A radial drag does not have an angular direction.
        if (this.center || radial > .88) this.axis = Math.abs(dx) > Math.abs(dy) ? "x" : "y";
        this.moved = true;
      }
      this.previous = {x,y,r};
      const stride = Math.max(9,11*this.unit);
      let travel;
      if (this.axis) {
        travel = (this.axis === "x" ? dx : -dy) / stride;
      } else {
        // Ignore jumps through the centre of the shaft.
        const angle = angularChange(Math.atan2(p.y,p.x), Math.atan2(y,x));
        if (Math.min(r,p.r) < this.unit*11 || Math.abs(angle) > Math.PI*.85) {
          this.extension = null;
          return 0;
        }
        travel = angle / pitch;
        if (this.extension) {
          const along = dx*this.extension.x + dy*this.extension.y;
          if (r < 39*this.unit || Math.abs(along) < .55*length && radial < .45) this.extension = null;
          else travel = along/stride;
        } else if (r > 50*this.unit && radial > .55) {
          const sign = Math.sign(angle) || this.direction || 1;
          this.extension = {x:sign*dx/length,y:sign*dy/length};
          // Sparse pointer samples may jump straight from the rim well outside it.
          const extra = Math.min(length,Math.max(0,r-50*this.unit));
          travel = travel*(1-extra/length) + sign*extra/stride;
        }
      }
      // Measure travel in detents per millisecond, independent of event rate and zoom.
      // A short time filter avoids switching feel on alternating trackpad samples.
      const elapsed = time - this.lastTime;
      this.lastTime = time;
      // A paused knob has snapped back to its visible notch. Limit residual
      // travel on reversal so one full pitch back undoes exactly one step.
      if (elapsed > 90 && travel*this.lastStep < 0 && this.rest*this.lastStep > 0)
        this.rest = Math.max(-.25,Math.min(.25,this.rest));
      if (fine || !Number.isFinite(elapsed)) this.speed = 0;
      else {
        if (elapsed > 90 || travel*this.direction < 0) this.speed = 0;
        const dt = Math.max(2,elapsed);
        const velocity = Math.min(.14,Math.abs(travel)/dt);
        this.speed += (velocity-this.speed) * (1-Math.exp(-dt/21));
      }
      if (travel) this.direction = Math.sign(travel);
      this.rest += travel * (fine ? .25 : 1);
      // Slow turns have half a pitch of hysteresis. Fast turns follow the
      // pointer continuously, still issuing exactly one key per crossed notch.
      const steps = Math.trunc(this.rest + Math.sign(this.rest)*(.25 + .25*this.fluidity));
      if (steps) this.lastStep = steps;
      this.rest -= steps;
      return steps || 0;
    }
    get fluidity() {
      const t = Math.max(0,Math.min(1,(this.speed-.010)/.030));
      return t*t*(3-2*t);
    }
    get deflection() {
      // At speed the indicated angle is the exact travelled angle. At rest
      // the marker is pulled into the nearest mechanical notch.
      const friction = this.rest * Math.abs(this.rest) * .38;
      return friction + this.fluidity*(this.rest-friction);
    }
  }

  function dial(keys, label, onKey, onDrag = () => {}) {
    const knob = document.createElement("div");
    const rotor = document.createElement("span");
    const center = document.createElement(keys.includes("press") ? "button" : "span");
    const readout = document.createElement("span");
    const scroll = new ScrollSteps();
    let gesture, rolling, step = 0, origin = 0, lastTurn = -Infinity;
    knob.className = "dial";
    knob.tabIndex = 0;
    knob.setAttribute("role","spinbutton");
    knob.setAttribute("aria-label",label + " 转盘");
    knob.setAttribute("aria-valuenow","0");
    knob.setAttribute("aria-keyshortcuts","ArrowLeft ArrowRight ArrowUp ArrowDown" +
      (keys.includes("press") ? " Enter Space" : ""));
    knob.title = "转动外圈，或按住并向外拖动。按住 Shift 精调。也可用滚轮、触控板和方向键" +
      (keys.includes("press") ? "，点 OK 或按回车确认" : "") +
      (keys.includes("long_press") ? "，按住 OK 可长按" : "");
    rotor.className = "dial-ring";
    rotor.setAttribute("aria-hidden","true");
    readout.className = "dial-reading";
    readout.setAttribute("aria-hidden","true");
    center.className = "dial-center";
    if (keys.includes("press")) {
      center.type = "button";
      center.textContent = "OK";
      center.setAttribute("aria-label",label + " 确认 · OK");
      center.dataset.key = "press";
      // Assistive technology clicks need not have a pointer sequence.
      center.onclick = event => { if (event.detail === 0) onKey("press"); };
    } else {
      center.setAttribute("aria-hidden","true");
    }
    knob.append(rotor,center,readout);

    function paint(offset = 0) {
      knob.style.setProperty("--angle",(step + offset)*15 + "deg");
    }
    function settle() {
      clearTimeout(rolling);
      rolling = setTimeout(() => knob.classList.remove("turning"),430);
    }
    function turn(count) {
      const now = performance.now();
      if (!gesture && now-lastTurn > 420) origin = step;
      lastTurn = now;
      for (let i=0; i<Math.abs(count); i++) {
        if (onKey(count > 0 ? "right" : "left") === false) break;
        step += Math.sign(count);
      }
      paint();
      knob.setAttribute("aria-valuenow",String(step));
      readout.textContent = (step > origin ? "+" : "") + (step-origin);
      knob.classList.add("turning");
      if (!gesture) settle();
    }
    knob.addEventListener("wheel", event => {
      if (event.ctrlKey || event.metaKey) return;
      event.preventDefault();
      event.stopPropagation();
      if (gesture) return;
      const steps = scroll.read(event);
      if (steps) turn(steps);
    }, {passive:false});

    knob.onkeydown = event => {
      if (event.altKey || event.ctrlKey || event.metaKey || gesture) return;
      const count = turnKeys[event.key];
      if (count) {
        event.preventDefault();
        turn(count);
      } else if (keys.includes("press") && (event.key === "Enter" || event.key === " ")) {
        event.preventDefault();
        if (!event.repeat) onKey(event.shiftKey && keys.includes("long_press") ? "long_press" : "press");
      }
    };

    function move(event) {
      const g = gesture;
      if (!g || event.pointerId !== g.id || g.held) return;
      if (!knob.isConnected || (event.type === "pointermove" && event.pointerType === "mouse" && !(event.buttons & 1))) return release();
      const samples = event.getCoalescedEvents?.();
      for (const sample of samples?.length ? samples : [event]) {
        const steps = g.drag.move(sample.clientX-g.cx,sample.clientY-g.cy,event.shiftKey,sample.timeStamp);
        if (steps) turn(steps);
      }
      if (g.drag.moved) {
        clearTimeout(g.holdTimer);
        knob.classList.toggle("fine",event.shiftKey);
        paint(g.drag.deflection);
        clearTimeout(g.restTimer);
        g.restTimer = setTimeout(() => {
          if (gesture !== g) return;
          g.drag.speed = 0;
          paint();
        },80);
      }
    }
    function release(event) {
      const g = gesture;
      if (!g || event?.pointerId !== undefined && g.id !== event.pointerId) return;
      if (event?.type === "blur" && event.target !== window) return;
      // A short flick can reach pointerup between animation frames. Include its
      // final position before deciding whether the gesture was a press on OK.
      if (event?.type === "pointerup" && knob.isConnected) move(event);
      g.listeners.abort();
      clearTimeout(g.holdTimer);
      clearTimeout(g.restTimer);
      gesture = null;
      if (knob.hasPointerCapture?.(g.id)) knob.releasePointerCapture(g.id);
      document.documentElement.classList.remove("dial-dragging");
      knob.classList.remove("held","long-held","fine");
      paint();
      settle();
      onDrag(false);
      if (event?.type === "pointerup" && knob.isConnected && !g.held && !g.drag.moved && g.drag.center && keys.includes("press")) onKey("press");
    }
    knob.onpointerdown = event => {
      if (!event.isPrimary || event.button !== 0 || gesture) return;
      event.preventDefault();
      knob.focus({preventScroll:true});
      const r = knob.getBoundingClientRect();
      const cx = r.left+r.width/2, cy = r.top+r.height/2;
      const drag = new DragSteps(event.clientX-cx,event.clientY-cy,r.width,event.timeStamp);
      const listeners = new AbortController();
      const options = {capture:true,signal:listeners.signal};
      gesture = {id:event.pointerId,drag,cx,cy,listeners};
      clearTimeout(rolling);
      knob.classList.remove("turning");
      origin = step;
      // Capture preserves ownership over neighbouring screens. Window listeners
      // keep older webviews usable if native capture is unavailable.
      window.addEventListener("pointermove",move,options);
      for (const name of ["pointerup","pointercancel","blur","pagehide"]) window.addEventListener(name,release,options);
      knob.addEventListener("lostpointercapture",release,options);
      try { knob.setPointerCapture(event.pointerId); } catch { /* Window listeners remain active. */ }
      document.documentElement.classList.add("dial-dragging");
      knob.classList.add("held");
      onDrag(true);
      if (drag.center && keys.includes("long_press")) {
        gesture.holdTimer = setTimeout(() => {
          if (!gesture || drag.moved || !knob.isConnected) return;
          gesture.held = true;
          knob.classList.add("long-held");
          onKey("long_press");
        },550);
      }
    };
    return knob;
  }

  // One serial channel per device generation. Bursts may be combined only for
  // adjacent equal detents, never across a press, a direction change or a swap.
  class Sequence {
    waiting = [];
    pending = false;
    constructor(valid, send, changed, batch = 1) {
      this.valid = valid;
      this.send = send;
      this.changed = changed;
      this.batch = batch;
    }
    enqueue(key) {
      if (!this.valid() || this.waiting.length >= 32*this.batch) return false;
      this.waiting.push(key);
      this.flush();
      return true;
    }
    async flush() {
      if (this.pending) return;
      this.pending = true;
      this.changed(true);
      try {
        while (this.waiting.length && this.valid()) {
          const key = this.waiting.shift();
          let count = 1;
          if (key === "left" || key === "right") {
            while (count < this.batch && this.waiting[0] === key) {
              this.waiting.shift();
              count++;
            }
          }
          if (!await this.send(key,count)) break;
        }
      } finally {
        this.waiting.length = 0;
        this.pending = false;
        this.changed(false);
      }
    }
  }
  const legends = {
    menu:["MENU","菜单"],mode:["MODE","模式"],settings:["","设置","settings"],home:["","主页","home"],
    press:["OK","确认"],long_press:["HOLD","长按"],group:["GR","分组"],battery:["","电池页","battery"],
    ttl_receive:["GR+TEST","切换 TTL 接收（G3 按住开机）"],
    channel_up:["CH+","提高频道"],channel_down:["CH−","降低频道"],left:["‹","向左"],right:["›","向右"],
    test:["","同步试闪","bolt"],test_flash:["","本机试闪","bolt"],power:["","电源","power"]
  };
  function face(key, label, action) {
    const [legend,title,glyph] = legends[key] || [key.toUpperCase(),key];
    const button = document.createElement("button");
    button.type = "button";
    button.className = "hw-key";
    button.dataset.key = key;
    button.title = label + " · " + title;
    button.setAttribute("aria-label",button.title);
    if (glyph) button.append(Luma.icon(glyph));
    else button.textContent = legend;
    if (action) button.onclick = action;
    return button;
  }

  function power(on, label, change, tap) {
    const button = face("power",label);
    const action = on ? "关机" : "开机";
    button.classList.add("power-button");
    button.setAttribute("aria-pressed", String(on));
    button.title = label + (tap && on ? " · 单击试闪，" : " · ") + "长按" + action;
    button.dataset.hint = "长按" + action;
    button.setAttribute("aria-label",button.title);
    if (tap && on) {
      button.classList.add("shared-test");
      button.replaceChildren(Luma.icon("bolt"));
    }
    return holdButton(button, tap && on ? tap : null, () => change(!on));
  }

  function holdButton(button, tap, hold) {
    let timer, hint, pointer;
    function stop() {
      clearTimeout(timer);
      timer = undefined;
      button.classList.remove("holding");
      window.removeEventListener("blur",stop);
    }
    function start() {
      if (timer || button.disabled) return;
      button.classList.remove("hinting");
      button.classList.add("holding");
      window.addEventListener("blur",stop);
      timer = setTimeout(() => {
        stop();
        if (button.isConnected && !button.disabled) hold();
      },850);
    }
    function shortPress() {
      if (!timer) return;
      stop();
      if (!button.isConnected || button.disabled) return;
      if (tap) { tap(); return; }
      clearTimeout(hint);
      button.classList.add("hinting");
      hint = setTimeout(() => button.classList.remove("hinting"),1400);
    }
    button.onclick = event => {
      if (event.detail === 0 && !timer && !button.disabled) tap?.();
    };
    button.onpointerdown = event => {
      if (event.button !== 0 || !event.isPrimary) return;
      event.preventDefault();
      pointer = event.pointerId;
      button.setPointerCapture(pointer);
      button.focus({preventScroll:true});
      start();
    };
    button.onpointermove = event => {
      if (event.pointerId !== pointer || !timer) return;
      const r = button.getBoundingClientRect();
      if (event.clientX < r.left-6 || event.clientX > r.right+6 || event.clientY < r.top-6 || event.clientY > r.bottom+6) stop();
    };
    button.onpointerup = event => { if (event.pointerId === pointer) shortPress(); };
    button.onpointercancel = button.onlostpointercapture = button.onblur = stop;
    button.onkeydown = event => {
      if (event.key !== "Enter" && event.key !== " ") return;
      event.preventDefault();
      if (!event.repeat) start();
    };
    button.onkeyup = event => {
      if (event.key === "Enter" || event.key === " ") { event.preventDefault(); shortPress(); }
    };
    return button;
  }

  return {supported,angularChange,ScrollSteps,DragSteps,dial,face,power,holdButton,Sequence};
})();
if (typeof module !== "undefined") module.exports = Rotary;
