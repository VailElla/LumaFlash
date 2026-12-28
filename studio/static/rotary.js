/* Relative rotary encoder. A delta is always one physical detent, independent of the screen DPI. */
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
      // Notched mice send lines or large pixel deltas. Precision trackpads deliver small bursts.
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

  function dial(keys, label, onKey, onDrag = () => {}) {
    const knob = document.createElement("div");
    const rotor = document.createElement("span");
    const center = document.createElement(keys.includes("press") ? "button" : "span");
    const scroll = new ScrollSteps();
    let gesture, rolling, step = 0;
    knob.className = "dial";
    knob.tabIndex = 0;
    knob.setAttribute("role","spinbutton");
    knob.setAttribute("aria-label",label + " 转盘");
    knob.setAttribute("aria-valuenow","0");
    knob.setAttribute("aria-keyshortcuts","ArrowLeft ArrowRight ArrowUp ArrowDown" +
      (keys.includes("press") ? " Enter Space" : ""));
    knob.title = "在转盘上滚动或环形拖动。方向键微调" +
      (keys.includes("press") ? "，点中央或按回车确认" : "") +
      (keys.includes("long_press") ? "，按住中央可长按" : "");
    rotor.className = "dial-ring";
    rotor.setAttribute("aria-hidden","true");
    center.className = "dial-center";
    if (keys.includes("press")) {
      center.type = "button";
      center.textContent = "按下";
      center.setAttribute("aria-label",label + " 转盘按下");
      center.dataset.key = "press";
      // Assistive technology and keyboard clicks do not produce a pointer sequence.
      center.onclick = event => { if (event.detail === 0) onKey("press"); };
    } else {
      center.setAttribute("aria-hidden","true");
    }
    knob.append(rotor,center);

    function turn(count) {
      for (let i=0; i<Math.abs(count); i++) {
        if (onKey(count > 0 ? "right" : "left") === false) break;
        step += Math.sign(count);
      }
      knob.style.setProperty("--angle", step * 15 + "deg");
      knob.setAttribute("aria-valuenow",String(step));
      knob.classList.add("turning");
      clearTimeout(rolling);
      rolling = setTimeout(() => knob.classList.remove("turning"),180);
    }

    knob.addEventListener("wheel", event => {
      if (event.ctrlKey || event.metaKey || gesture) return;
      event.preventDefault();
      event.stopPropagation();
      const steps = scroll.read(event);
      if (steps) turn(steps);
    }, {passive:false});

    knob.onkeydown = event => {
      if (event.altKey || event.ctrlKey || event.metaKey) return;
      const count = turnKeys[event.key];
      if (count) {
        event.preventDefault();
        turn(count);
      } else if (keys.includes("press") && (event.key === "Enter" || event.key === " ")) {
        event.preventDefault();
        if (!event.repeat) onKey(event.shiftKey && keys.includes("long_press") ? "long_press" : "press");
      }
    };

    function point(event) {
      const r = knob.getBoundingClientRect();
      const x = event.clientX - r.left - r.width/2, y = event.clientY - r.top - r.height/2;
      return {x,y,angle:Math.atan2(y,x),radius:Math.hypot(x,y),unit:r.width/80};
    }
    knob.onpointerdown = event => {
      if (!event.isPrimary || event.button !== 0 || gesture) return;
      event.preventDefault();
      knob.setPointerCapture(event.pointerId);
      knob.focus({preventScroll:true});
      const start = point(event);
      gesture = {id:event.pointerId,start,last:start,sum:0,moved:false,center:start.radius < 21 * start.unit};
      knob.classList.add("held");
      onDrag(true);
      if (gesture.center && keys.includes("long_press")) {
        gesture.holdTimer = setTimeout(() => {
          if (!gesture || gesture.moved || !knob.isConnected) return;
          gesture.held = true;
          knob.classList.add("long-held");
          onKey("long_press");
        },550);
      }
    };
    knob.onpointermove = event => {
      const g = gesture;
      if (!g || event.pointerId !== g.id || g.held) return;
      const p = point(event);
      const dx = p.x - g.start.x, dy = p.y - g.start.y;
      if (!g.moved && Math.hypot(dx,dy) < 4 * p.unit) return;
      g.moved = true;
      clearTimeout(g.holdTimer);
      if (g.center) {
        // A straight drag from the centre also works on small touch screens.
        g.axis ||= Math.abs(dx) >= Math.abs(dy) ? "x" : "y";
        const distance = g.axis === "x" ? p.x - g.last.x : g.last.y - p.y;
        g.sum += distance / (13 * p.unit);
      } else if (Math.min(g.last.radius,p.radius) > 11 * p.unit) {
        g.sum += angularChange(g.last.angle,p.angle) / pitch;
      }
      g.last = p;
      const detents = Math.trunc(g.sum);
      if (detents) {
        g.sum -= detents;
        turn(detents);
      }
    };
    function release(event) {
      const g = gesture;
      if (!g || g.id !== event.pointerId) return;
      clearTimeout(g.holdTimer);
      gesture = null;
      onDrag(false);
      knob.classList.remove("held","long-held");
      if (event.type !== "pointerup" || g.held) return;
      // A fractional CSS pixel at the release point can leave a quarter turn just shy of six steps.
      if (g.moved && Math.abs(g.sum) >= .75) turn(Math.sign(g.sum));
      if (!g.moved && g.center && keys.includes("press")) onKey("press");
    }
    knob.onpointerup = knob.onpointercancel = knob.onlostpointercapture = release;
    return knob;
  }

  // Bind pending events to the current screen generation. Never deliver old turns to a replacement.
  class Sequence {
    waiting = [];
    pending = false;
    constructor(valid, send, changed) {
      this.valid = valid;
      this.send = send;
      this.changed = changed;
    }
    enqueue(key) {
      if (!this.valid() || this.waiting.length >= 32) return false;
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
          if (!await this.send(this.waiting.shift())) break;
        }
      } finally {
        this.waiting.length = 0;
        this.pending = false;
        this.changed(false);
      }
    }
  }
  return {supported,angularChange,ScrollSteps,dial,Sequence};
})();
if (typeof module !== "undefined") module.exports = Rotary;
