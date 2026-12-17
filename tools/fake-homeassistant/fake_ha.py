#!/usr/bin/env python3
"""Fake Home Assistant: a test stand-in for checking a board's Home Assistant support
without owning a Home Assistant server.

It does the part of Home Assistant that matters to the board: it listens to the MQTT
broker, picks up the board's "discovery" messages, builds the same entities Home
Assistant would, checks each one against Home Assistant's own rules, and gives you a
web page (port 8123, like the real thing) to see their states and press, type, slide
and switch them. Everything sent and received is listed at the bottom of the page.

    python3 fake_ha.py [--broker 127.0.0.1] [--port 1883] [--user U --password P] [--web-port 8123]

Needs paho-mqtt (python3-paho-mqtt). jinja2 is used for value templates if installed.
"""
import argparse
import html
import json
import os
import re
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

import paho.mqtt.client as mqtt

HERE = os.path.dirname(os.path.abspath(__file__))
RULES = json.load(open(os.path.join(HERE, "ha_rules.json")))
ABBR = dict(RULES["ABBREVIATIONS"], obj_id="object_id")  # obj_id: old short name, gone from HA
DEV_ABBR = RULES["DEVICE_ABBREVIATIONS"]
ALLOWED = RULES["keys"]
PREFIX = "homeassistant"

NEEDS = {  # what Home Assistant refuses an entity without
    "button": ["command_topic"], "text": ["command_topic"], "number": ["command_topic"],
    "select": ["command_topic", "options"], "switch": ["command_topic"], "light": ["command_topic"],
    "sensor": ["state_topic"], "image": [],
}

try:
    import jinja2
    _J = jinja2.Environment()
except ImportError:
    _J = None

lock = threading.Lock()
entities = {}      # key -> entity dict
log = deque(maxlen=60)
status = {"connected": False, "broker": "", "error": ""}
client = None


def note(direction, topic, payload):
    if isinstance(payload, (bytes, bytearray)):
        try:
            text = payload.decode("utf-8")
            if not text.isprintable() and "\n" not in text:
                raise ValueError
        except (UnicodeDecodeError, ValueError):
            text = "(%d bytes of binary data, e.g. a picture)" % len(payload)
    else:
        text = str(payload)
    if len(text) > 300:
        text = text[:300] + " ..."
    with lock:
        log.appendleft({"t": time.strftime("%H:%M:%S"), "dir": direction, "topic": topic, "payload": text})


def render(tpl, payload):
    """A value template, the way Home Assistant uses them."""
    if not tpl:
        return payload
    try:
        value_json = json.loads(payload)
    except ValueError:
        value_json = None
    if _J is not None:
        try:
            return _J.from_string(tpl).render(value=payload, value_json=value_json).strip()
        except Exception as e:
            return "(template error: %s)" % e
    m = re.fullmatch(r"\{\{\s*value_json\.(\w+)\s*\}\}", tpl.strip())
    if m and isinstance(value_json, dict):
        v = value_json.get(m.group(1))
        return "" if v is None else str(v)
    if re.fullmatch(r"\{\{\s*value\s*\}\}", tpl.strip()):
        return payload
    return "(template needs jinja2: %s)" % tpl


def expand(raw):
    """Undo the short names (abbreviations) and the ~ topic base, like Home Assistant."""
    cfg = {ABBR.get(k, k): v for k, v in raw.items()}
    dev = cfg.get("device")
    if isinstance(dev, dict):
        cfg["device"] = {DEV_ABBR.get(k, k): v for k, v in dev.items()}
    base = cfg.get("~")
    if base:
        for k, v in list(cfg.items()):
            if isinstance(v, str) and (k.endswith("_topic") or k == "topic"):
                if v.startswith("~"):
                    cfg[k] = base + v[1:]
                elif v.endswith("~"):
                    cfg[k] = v[:-1] + base
    return cfg


def check(comp, cfg):
    problems, notes = [], []
    allowed = set(ALLOWED.get(comp, [])) | {"~", "platform"}
    if comp not in ALLOWED:
        problems.append("This test stand-in does not know '%s' entities, so it cannot check them." % comp)
    for k in NEEDS.get(comp, []):
        if not cfg.get(k):
            problems.append("Missing '%s': Home Assistant would refuse this entity." % k)
    if comp == "image" and not (cfg.get("image_topic") or cfg.get("url_topic")):
        problems.append("Needs 'image_topic' or 'url_topic': Home Assistant would refuse this entity.")
    if comp == "light" and cfg.get("schema", "default") != "json":
        notes.append("Only JSON-schema lights are fully shown by this stand-in.")
    if not cfg.get("unique_id"):
        notes.append("No unique_id: Home Assistant would not let you rename it or put it on a device.")
    if comp in ALLOWED:
        for k in cfg:
            if k not in allowed:
                if k == "object_id":
                    notes.append("'object_id' is no longer used by Home Assistant (removed in 2026.4); it is "
                                 "ignored, so the entity ids come from the names instead. "
                                 "'default_entity_id' is the new option.")
                else:
                    notes.append("'%s' is not an option for %s entities: Home Assistant ignores it." % (k, comp))
    return problems, notes


def on_connect(c, userdata, flags, rc, *a):
    ok = (rc == 0) if isinstance(rc, int) else not getattr(rc, "is_failure", False)
    if not ok:
        status.update(connected=False, error="broker refused the connection (%s)" % rc)
        return
    status.update(connected=True, error="")
    c.subscribe(PREFIX + "/#")
    c.publish(PREFIX + "/status", "online", retain=False)   # Home Assistant's own "I'm here" message
    note("out", PREFIX + "/status", "online")


def on_disconnect(c, userdata, *a):
    status["connected"] = False


def subscribe_entity(e):
    cfg = e["cfg"]
    for k in ("state_topic", "availability_topic", "image_topic", "json_attributes_topic"):
        t = cfg.get(k)
        if isinstance(t, str) and t:
            client.subscribe(t)
    for a in cfg.get("availability") or []:
        if isinstance(a, dict) and a.get("topic"):
            client.subscribe(a["topic"])


def on_message(c, userdata, msg):
    topic, payload = msg.topic, msg.payload
    note("in", topic, payload)
    parts = topic.split("/")
    if parts[0] == PREFIX and parts[-1] == "config" and len(parts) in (4, 5):
        comp, obj = parts[1], "/".join(parts[2:-1])
        key = comp + "/" + obj
        if not payload:
            with lock:
                entities.pop(key, None)       # an empty config means "remove this entity"
            return
        try:
            raw = json.loads(payload)
            assert isinstance(raw, dict)
        except (ValueError, AssertionError):
            with lock:
                entities[key] = {"key": key, "comp": comp, "cfg": {}, "name": obj,
                                 "problems": ["The config message is not valid JSON."], "notes": [],
                                 "state": None, "avail": None, "image": None, "attrs": None}
            return
        cfg = expand(raw)
        problems, notes = check(comp, cfg)
        dev = cfg.get("device") or {}
        with lock:
            old = entities.get(key, {})
            entities[key] = {"key": key, "comp": comp, "cfg": cfg, "raw": raw,
                             "name": cfg.get("name") or obj, "device": dev.get("name", "(no device)"),
                             "problems": problems, "notes": notes,
                             "state": old.get("state"), "avail": old.get("avail"),
                             "image": old.get("image"), "attrs": old.get("attrs")}
        subscribe_entity(entities[key])
        return
    text = payload.decode("utf-8", "replace") if payload else ""
    with lock:
        for e in entities.values():
            cfg = e["cfg"]
            if cfg.get("state_topic") == topic:
                e["state"] = text
            if cfg.get("image_topic") == topic:
                e["image"] = bytes(payload)
                e["image_time"] = time.strftime("%H:%M:%S")
            if cfg.get("json_attributes_topic") == topic:
                e["attrs"] = text
            if cfg.get("availability_topic") == topic:
                e["avail"] = text == cfg.get("payload_available", "online")
            for a in cfg.get("availability") or []:
                if isinstance(a, dict) and a.get("topic") == topic:
                    e["avail"] = text == a.get("payload_available", "online")


def shown_state(e):
    cfg, comp, s = e["cfg"], e["comp"], e["state"]
    if comp in ("button", "text") and not cfg.get("state_topic"):
        return None
    if comp == "image":
        return None
    if s is None:
        return "unknown"
    if comp == "light":
        try:
            d = json.loads(s)
            col = d.get("color") or {}
            return {"on": d.get("state") == cfg.get("payload_on", "ON"),
                    "rgb": "#%02x%02x%02x" % (int(col.get("r", 0)), int(col.get("g", 0)), int(col.get("b", 0)))}
        except (ValueError, AttributeError, TypeError):
            return "unreadable: " + s[:80]
    v = render(cfg.get("value_template"), s)
    if comp == "switch":
        on = cfg.get("state_on", cfg.get("payload_on", "ON"))
        return "on" if v == on else "off" if v == cfg.get("state_off", cfg.get("payload_off", "OFF")) else "unknown (%s)" % v
    return v


def publish(topic, payload, retain=False):
    client.publish(topic, payload, qos=0, retain=retain)
    note("out", topic, payload)


def command(key, value):
    with lock:
        e = entities.get(key)
    if not e:
        return "That entity has gone."
    cfg, comp = e["cfg"], e["comp"]
    t = cfg.get("command_topic")
    if not t:
        return "This entity cannot be controlled."
    r = bool(cfg.get("retain"))
    if comp == "button":
        publish(t, cfg.get("payload_press", "PRESS"), r)
    elif comp == "switch":
        publish(t, cfg.get("payload_on", "ON") if value == "on" else cfg.get("payload_off", "OFF"), r)
    elif comp == "light":
        if value == "off":
            publish(t, json.dumps({"state": "OFF"}), r)
        else:
            h = value.lstrip("#")
            rgb = {"r": int(h[0:2], 16), "g": int(h[2:4], 16), "b": int(h[4:6], 16)}
            publish(t, json.dumps({"state": "ON", "color": rgb}), r)
    elif comp == "number":
        try:
            n = float(value)
        except ValueError:
            return "Not a number."
        lo, hi = float(cfg.get("min", 1)), float(cfg.get("max", 100))
        if not lo <= n <= hi:
            return "Home Assistant would only allow %g to %g." % (lo, hi)
        publish(t, str(int(n)) if n == int(n) else str(n), r)
    elif comp == "select":
        if value not in (cfg.get("options") or []):
            return "Not one of the options."
        publish(t, value, r)
    elif comp == "text":
        mx = int(cfg.get("max", 255))
        if len(value) > mx:
            return "Home Assistant would only allow %d characters." % mx
        publish(t, value, r)
    else:
        publish(t, value, r)
    return ""


# ---------------------------------------------------------------- web page
PAGE = """<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Fake Home Assistant</title>
<style>
body{font-family:system-ui,Segoe UI,Arial,sans-serif;background:#f1f3f6;margin:0;color:#222}
header{background:#03a9f4;color:#fff;padding:14px 18px;font-size:20px}
header small{display:block;font-size:13px;opacity:.9}
main{padding:12px;max-width:1100px;margin:auto}
.dev{background:#fff;border-radius:12px;box-shadow:0 1px 3px #0002;margin:12px 0;padding:12px 16px}
h2{margin:4px 0 8px;font-size:18px}
h3{font-size:13px;text-transform:uppercase;color:#777;margin:14px 0 4px}
.row{display:flex;align-items:center;gap:10px;padding:8px 0;border-top:1px solid #eee;flex-wrap:wrap}
.name{flex:1 1 220px}.name small{color:#888;display:block;font-size:11px}
.ctl{display:flex;gap:6px;align-items:center}
.val{font-weight:600}
button{background:#03a9f4;color:#fff;border:0;border-radius:6px;padding:7px 12px;cursor:pointer}
button.off{background:#9e9e9e}
input[type=text]{padding:6px;border:1px solid #ccc;border-radius:6px;width:180px}
select{padding:6px;border-radius:6px}
.bad{background:#ffebee;color:#b71c1c;border-radius:6px;padding:4px 8px;margin:4px 0;font-size:13px;width:100%}
.warn{background:#fff8e1;color:#7a5b00;border-radius:6px;padding:4px 8px;margin:4px 0;font-size:13px;width:100%}
.unav{opacity:.45}
img.screen{image-rendering:pixelated;max-width:100%;border:4px solid #222;border-radius:4px;background:#000}
table{width:100%;border-collapse:collapse;font-size:12px;font-family:Consolas,monospace}
td{border-top:1px solid #eee;padding:3px 6px;vertical-align:top;word-break:break-all}
.in{color:#2e7d32}.out{color:#c62828}
#msg{position:fixed;bottom:12px;left:50%;transform:translateX(-50%);background:#323232;color:#fff;padding:8px 16px;border-radius:6px;display:none}
.summary{font-size:14px;margin:4px 0}
</style></head><body>
<header>Fake Home Assistant <small id="conn">starting...</small></header>
<main><div id="devs"></div>
<div class="dev"><h2>MQTT messages</h2>
<p class="summary"><span class="in">IN</span> = the board told Home Assistant something.
<span class="out">OUT</span> = Home Assistant told the board to do something.</p>
<table id="log"></table></div></main><div id="msg"></div>
<script>
const GROUPS={controls:"Controls",sensors:"Sensors",config:"Configuration",diagnostic:"Diagnostic"};
let editing=false;
function esc(s){return String(s).replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]))}
function toast(t){const m=document.getElementById("msg");m.textContent=t;m.style.display="block";setTimeout(()=>m.style.display="none",2500)}
async function send(key,value){
  const r=await fetch("/api/command",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({key,value})});
  const j=await r.json(); toast(j.error||"Sent"); setTimeout(load,700);
}
function ctl(e){
  const k=esc(e.key), s=e.state;
  switch(e.comp){
   case "button": return `<button onclick="send('${k}','')">Press</button>`;
   case "text": return `<input type="text" id="t_${k}" maxlength="${e.max||255}" placeholder="type here" onfocus="editing=true" onblur="editing=false">
       <button onclick="send('${k}',document.getElementById('t_${k}').value)">Send</button>`+(s!=null?` <span class="val">${esc(s)}</span>`:"");
   case "number": return `<input type="range" min="${e.min}" max="${e.max}" step="${e.step}" value="${parseFloat(s)||0}"
       onfocus="editing=true" onblur="editing=false" oninput="this.nextElementSibling.textContent=this.value+'${esc(e.unit||"")}'"
       onchange="send('${k}',this.value)"><span class="val">${esc(s)}${esc(e.unit||"")}</span>`;
   case "select": return `<select onfocus="editing=true" onblur="editing=false" onchange="send('${k}',this.value)">`+
       e.options.map(o=>`<option ${o==s?"selected":""}>${esc(o)}</option>`).join("")+`</select>`;
   case "switch": return `<button class="${s=="on"?"":"off"}" onclick="send('${k}','${s=="on"?"off":"on"}')">${s=="on"?"ON":"OFF"}</button>`;
   case "light": { const on=s&&s.on, c=(s&&s.rgb)||"#ffffff";
       return `<input type="color" value="${c}" onfocus="editing=true" onblur="editing=false" onchange="send('${k}',this.value)">
       <button class="${on?"":"off"}" onclick="send('${k}','${on?"off":c}')">${on?"ON":"OFF"}</button>`;}
   case "image": return e.has_image?`<div style="width:100%"><img class="screen" src="/img?key=${encodeURIComponent(e.key)}&t=${Date.now()}"><br><small>updated ${esc(e.image_time)}</small></div>`:"<i>no picture yet</i>";
   default: return `<span class="val">${esc(s==null?"":s)}</span>${e.unit?" "+esc(e.unit):""}`;
  }
}
async function load(){
  if(editing) return;
  const d=await (await fetch("/api/entities")).json();
  document.getElementById("conn").textContent=d.connected?("Connected to the MQTT broker at "+d.broker):("NOT connected to the MQTT broker at "+d.broker+" "+d.error);
  const byDev={};
  d.entities.forEach(e=>{(byDev[e.device]=byDev[e.device]||[]).push(e)});
  let h="";
  if(!d.entities.length) h=`<div class="dev"><h2>Waiting for a board...</h2>Nothing has announced itself yet. On the board's Features page, turn on Home Assistant and set the broker to this computer.</div>`;
  for(const dev in byDev){
    const list=byDev[dev], bad=list.filter(e=>e.problems.length).length;
    const common=list[0].notes.filter(n=>list.every(e=>e.notes.includes(n)));   // say these once, not 24 times
    list.forEach(e=>e.own=e.notes.filter(n=>!common.includes(n)));
    const warn=list.filter(e=>e.own.length).length;
    h+=`<div class="dev"><h2>${esc(dev)}</h2><p class="summary">${list.length} entities found. `+
       (bad?`<b style="color:#b71c1c">${bad} would be refused by Home Assistant.</b> `:`<b style="color:#2e7d32">None refused.</b> `)+
       (warn?`${warn} have notes.`:"")+(list[0].avail===false?` <b style="color:#b71c1c">The board says it is OFFLINE.</b>`:"")+`</p>`;
    h+=common.map(p=>`<div class="warn">All entities: ${esc(p)}</div>`).join("");
    for(const g in GROUPS){
      const items=list.filter(e=>e.group==g); if(!items.length) continue;
      h+=`<h3>${GROUPS[g]}</h3>`;
      items.forEach(e=>{
        h+=`<div class="row ${e.avail===false?"unav":""}"><div class="name">${esc(e.name)}<small>${esc(e.entity_id)}</small></div><div class="ctl">${ctl(e)}</div>`+
           e.problems.map(p=>`<div class="bad">${esc(p)}</div>`).join("")+e.own.map(p=>`<div class="warn">${esc(p)}</div>`).join("")+`</div>`;
      });
    }
    h+=`</div>`;
  }
  document.getElementById("devs").innerHTML=h;
  document.getElementById("log").innerHTML=d.log.map(l=>`<tr><td>${l.t}</td><td class="${l.dir}">${l.dir.toUpperCase()}</td><td>${esc(l.topic)}</td><td>${esc(l.payload)}</td></tr>`).join("");
}
load(); setInterval(load,2000);
</script></body></html>"""


def slug(s):
    return re.sub(r"[^a-z0-9]+", "_", str(s).lower()).strip("_")


def entity_json(e):
    cfg, comp = e["cfg"], e["comp"]
    cat = cfg.get("entity_category")
    group = "config" if cat == "config" else "diagnostic" if cat == "diagnostic" else \
        "sensors" if comp in ("sensor", "binary_sensor", "image") else "controls"
    dev = e.get("device", "")
    name = e["name"]
    eid = cfg.get("default_entity_id") or "%s.%s" % (comp, slug((dev + " " + name) if dev and name else name))
    return {"key": e["key"], "comp": comp, "name": name, "device": dev, "group": group, "entity_id": eid,
            "state": shown_state(e), "avail": e.get("avail"), "problems": e["problems"], "notes": e["notes"],
            "options": cfg.get("options") or [], "min": cfg.get("min", 1 if comp == "number" else 0),
            "max": cfg.get("max", 100 if comp == "number" else 255), "step": cfg.get("step", 1),
            "unit": cfg.get("unit_of_measurement", ""), "has_image": bool(e.get("image")),
            "image_time": e.get("image_time", "")}


class Web(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        u = urlparse(self.path)
        if u.path == "/":
            return self._send(200, PAGE, "text/html; charset=utf-8")
        if u.path == "/api/entities":
            with lock:
                ents = sorted((entity_json(e) for e in entities.values()), key=lambda x: (x["device"], x["name"]))
                lg = list(log)
            return self._send(200, json.dumps({"connected": status["connected"], "broker": status["broker"],
                                               "error": status["error"], "entities": ents, "log": lg}),
                              "application/json")
        if u.path == "/img":
            key = parse_qs(u.query).get("key", [""])[0]
            with lock:
                e = entities.get(key)
                img = e.get("image") if e else None
                ctype = (e or {}).get("cfg", {}).get("content_type", "image/png")
            if img:
                return self._send(200, img, ctype)
            return self._send(404, "no picture", "text/plain")
        self._send(404, "not found", "text/plain")

    def do_POST(self):
        if self.path != "/api/command":
            return self._send(404, "not found", "text/plain")
        try:
            n = int(self.headers.get("Content-Length", 0))
            d = json.loads(self.rfile.read(n))
            err = command(str(d["key"]), str(d.get("value", "")))
        except Exception as e:
            err = "Error: %s" % html.escape(str(e))
        self._send(200, json.dumps({"error": err}), "application/json")


def main():
    global client
    p = argparse.ArgumentParser(description="Fake Home Assistant for testing MQTT discovery")
    p.add_argument("--broker", default="127.0.0.1")
    p.add_argument("--port", type=int, default=1883)
    p.add_argument("--user", default="")
    p.add_argument("--password", default="")
    p.add_argument("--web-port", type=int, default=8123)
    a = p.parse_args()
    status["broker"] = "%s:%d" % (a.broker, a.port)
    try:
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="fake-homeassistant")
    except AttributeError:      # paho-mqtt 1.x
        client = mqtt.Client(client_id="fake-homeassistant")
    if a.user:
        client.username_pw_set(a.user, a.password)
    client.on_connect, client.on_disconnect, client.on_message = on_connect, on_disconnect, on_message
    client.reconnect_delay_set(2, 30)
    client.connect_async(a.broker, a.port, keepalive=30)
    client.loop_start()
    srv = ThreadingHTTPServer(("0.0.0.0", a.web_port), Web)
    print("Fake Home Assistant: web page on port %d, MQTT broker %s" % (a.web_port, status["broker"]), flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
