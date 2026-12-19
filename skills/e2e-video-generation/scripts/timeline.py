#!/usr/bin/env python3
"""Build the runtime timeline IR for a project.

timing.json is the authored source. This module turns it plus the real browser
timelines (GSAP) into materials/timeline.json: one normalized timeline with
scene/event/page/annotation data that QA can reason about.

It needs Playwright plus a locally installed Chromium browser. The browser is
only used locally; no network access is required after dependencies are set up.
"""
import argparse
import hashlib
import io
import json
import os
import re
import shutil
import sys
from pathlib import Path

SCHEMA = 1
IR_PATH = "materials/timeline.json"
SCENE_EPS = 0.0005


# Windows 控制台默认编码可能是 cp1252/cp936，统一按 UTF-8 输出，避免中文/符号报错
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            pass


def find_browser():
    """Return an installed Chromium/Chrome/Edge path, or None."""
    env = os.environ.get("EVG_BROWSER") or os.environ.get("CHROME_PATH")
    candidates = []
    if env:
        candidates.append(env)
    if os.name == "nt":
        local = os.environ.get("LOCALAPPDATA", "")
        pf = os.environ.get("PROGRAMFILES", r"C:\Program Files")
        pf86 = os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")
        candidates += [
            os.path.join(pf, "Google", "Chrome", "Application", "chrome.exe"),
            os.path.join(local, "Google", "Chrome", "Application", "chrome.exe"),
            os.path.join(pf86, "Microsoft", "Edge", "Application", "msedge.exe"),
            os.path.join(pf, "Microsoft", "Edge", "Application", "msedge.exe"),
        ]
    elif sys.platform == "darwin":
        candidates += [
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            "/Applications/Chromium.app/Contents/MacOS/Chromium",
            "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
        ]
    else:
        candidates += [
            "/usr/bin/google-chrome",
            "/usr/bin/google-chrome-stable",
            "/usr/bin/chromium",
            "/usr/bin/chromium-browser",
            "/usr/bin/microsoft-edge",
        ]
    for path in candidates:
        if path and Path(path).is_file():
            return path
    for name in ("chrome", "google-chrome", "chromium", "chromium-browser", "msedge", "microsoft-edge"):
        path = shutil.which(name)
        if path:
            return path
    return None


def _timing_paths(project):
    project = Path(project).resolve()
    return project, project / "materials" / "timing.json", project / "series.json", project / "index.html"


def source_hash(project):
    """Hash the files that affect the rendered timeline (not generated outputs)."""
    project = Path(project).resolve()
    files = []
    for rel in ("materials/timing.json", "series.json", "index.html"):
        p = project / rel
        if p.is_file():
            files.append(p)
    for p in sorted((project / "compositions").rglob("*.html")):
        if p.is_file():
            files.append(p)
    for p in sorted((project / "assets").rglob("*")):
        if p.is_file() and p.suffix in (".css", ".js") and p.name != "timing.js" and "voice" not in p.parts:
            files.append(p)
    for sub in ("fonts",):
        for p in sorted((project / "assets" / sub).glob("*")):
            if p.is_file():
                files.append(p)
    h = hashlib.sha256()
    for p in sorted(set(files), key=lambda x: x.relative_to(project).as_posix()):
        rel = p.relative_to(project).as_posix()
        h.update(rel.encode("utf-8"))
        h.update(b"\0")
        h.update(p.read_bytes())
        h.update(b"\0")
    return h.hexdigest()


def load_ir(project):
    """Load materials/timeline.json; return None if it is absent or unreadable."""
    project = Path(project).resolve()
    path = project / IR_PATH
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _read_index(index_text, timing):
    width = height = fps = None
    try:
        w = re.search(r'id="root"[^>]*data-width="(\d+)"', index_text)
        h = re.search(r'id="root"[^>]*data-height="(\d+)"', index_text)
        f = re.search(r'data-fps="(\d+)"', index_text)
        if w:
            width = int(w.group(1))
        if h:
            height = int(h.group(1))
        if f:
            fps = int(f.group(1))
    except ValueError:
        pass
    return width or 1080, height or 1440, fps or 30


def _hosts(index_text, timing):
    scenes = {s.get("id"): s for s in timing.get("scenes", [])}
    out = []
    for m in re.finditer(r'<div id="([\w-]+)" class="clip"([^>]*)>', index_text):
        hid, attrs = m.group(1), m.group(2)

        def attr(name):
            mm = re.search(rf'{re.escape(name)}="([^"]*)"', attrs)
            return mm.group(1) if mm else None

        scene_id = attr("data-scene")
        scene = scenes.get(scene_id)
        out.append({
            "id": hid,
            "comp": attr("data-composition-id") or hid,
            "src": attr("data-composition-src") or "",
            "scene": scene_id,
            "start": float(attr("data-start")) if attr("data-start") is not None else (scene or {}).get("t0", 0),
            "dur": float(scene["dur"]) if scene else 0,
        })
    return out


CAPTURE_JS = r"""
(args) => {
  const hosts = args.hosts, W = args.width, H = args.height;
  const out = { scenes: [], audio: [] };
  const round = (n) => Math.round(n * 1000) / 1000;
  const clamp = (n, lo, hi) => Math.max(lo, Math.min(hi, n));
  const css = (el, w) => w.getComputedStyle(el);
  const selectorOf = (el) => {
    if (el.id) return "#" + el.id;
    const tag = el.tagName.toLowerCase();
    let cls = "";
    try { cls = el.className; } catch (e) {}
    if (cls && typeof cls !== "string") cls = el.getAttribute("class") || "";
    const cs = String(cls || "").trim().split(/\s+/).filter(Boolean).slice(0, 3);
    return tag + (cs.length ? "." + cs.join(".") : "");
  };
  const directText = (el) => {
    let s = "";
    for (const n of el.childNodes) if (n.nodeType === 3) s += n.textContent;
    return s.replace(/\s+/g, " ").trim().slice(0, 40);
  };
  const rectOf = (el) => {
    const r = el.getBoundingClientRect();
    return { x: round(r.left), y: round(r.top), w: round(r.width), h: round(r.height), right: round(r.right), bottom: round(r.bottom) };
  };
  const visibleInfo = (el) => {
    const w = el.ownerDocument.defaultView;
    const cs0 = css(el, w);
    let op = 1, n = el;
    while (n && n.nodeType === 1) {
      const v = parseFloat(css(n, w).opacity || "1");
      op *= Number.isFinite(v) ? v : 1;
      n = n.parentElement;
    }
    const r = el.getBoundingClientRect();
    const inView = r.width > 0.5 && r.height > 0.5 && r.right > 0 && r.bottom > 0 && r.left < W && r.top < H;
    const shown = cs0.display !== "none" && cs0.visibility !== "hidden" && cs0.visibility !== "collapse" && el.getClientRects().length > 0 && inView;
    return { shown: shown, opacity: round(op) };
  };
  const parseTip = (s) => {
    if (!s) return null;
    const parts = String(s).split(/[,\s]+/).map(Number);
    if (parts.length !== 2 || !parts.every(Number.isFinite)) return null;
    return { fx: clamp(parts[0], 0, 1), fy: clamp(parts[1], 0, 1) };
  };
  const edgeTip = (r, dir) => {
    if (dir === "up") return { x: round(r.x + r.w / 2), y: round(r.y) };
    if (dir === "left") return { x: round(r.x), y: round(r.y + r.h / 2) };
    if (dir === "right") return { x: round(r.right), y: round(r.y + r.h / 2) };
    return { x: round(r.x + r.w / 2), y: round(r.bottom) };
  };
  const area = (a, b) => {
    const x = Math.max(0, Math.min(a.right, b.right) - Math.max(a.x, b.x));
    const y = Math.max(0, Math.min(a.bottom, b.bottom) - Math.max(a.y, b.y));
    return x * y;
  };
  for (const host of hosts) {
    if (!host.scene) continue;
    const frame = document.getElementById(host.id);
    const baseOut = { scene: host.scene, host: host.id, comp: host.comp, missing: null, warnings: [] };
    if (!frame) { baseOut.missing = "iframe"; out.scenes.push(baseOut); continue; }
    const w = frame.contentWindow, doc = frame.contentDocument;
    const tl = w && w.__timelines && w.__timelines[host.comp];
    if (!tl) { baseOut.missing = "timeline"; out.scenes.push(baseOut); continue; }
    const sceneDur = Number(host.dur) || 0;
    const elements = [], byEl = new Map();
    const addEl = (el, role) => {
      if (!el) return null;
      let item = byEl.get(el);
      if (!item) {
        item = { idx: elements.length, el: el, role: role || "target" };
        byEl.set(el, item);
        elements.push(item);
      } else if (role && item.role === "target") {
        item.role = role;
      }
      return item.idx;
    };
    const events = [];
    let objectEvents = 0;
    const walk = (timeline, offset) => {
      const kids = timeline.getChildren(false, true, true);
      for (const c of kids) {
        if (typeof c.getChildren === "function") {
          walk(c, offset + (c.startTime ? c.startTime() : 0));
          continue;
        }
        const start = offset + (c.startTime ? c.startTime() : 0);
        const total = c.totalDuration ? c.totalDuration() : c.duration();
        const end = Number.isFinite(total) ? start + total : null;
        const vars = c.vars || {};
        const targets = typeof c.targets === "function" ? c.targets() : [];
        const tgt = [];
        let nonDom = 0;
        for (const t of targets) {
          if (t && t.nodeType === 1) tgt.push(addEl(t));
          else nonDom++;
        }
        if (!tgt.length) { objectEvents++; continue; }
        const props = {};
        for (const k of ["opacity", "autoAlpha", "visibility", "display", "x", "y", "scale", "scaleX", "scaleY", "rotation", "clipPath", "filter", "width", "height", "stagger", "repeat", "yoyo", "delay"]) {
          if (k in vars) {
            const v = vars[k];
            if (["number", "string", "boolean"].includes(typeof v)) props[k] = v;
          }
        }
        if (vars.startAt && typeof vars.startAt === "object") {
          const sa = {};
          for (const k of ["opacity", "autoAlpha", "visibility", "display", "x", "y", "scale", "clipPath"]) {
            if (k in vars.startAt && ["number", "string", "boolean"].includes(typeof vars.startAt[k])) sa[k] = vars.startAt[k];
          }
          if (Object.keys(sa).length) props.startAt = sa;
        }
        events.push({
          start: round(start), end: end == null ? null : round(end),
          targets: [...new Set(tgt)], props: props, non_dom: nonDom,
          repeat: typeof c.repeat === "function" ? c.repeat() : null,
        });
      }
    };
    walk(tl, 0);
    events.sort((a, b) => a.start - b.start || (a.end == null ? 1e9 : a.end) - (b.end == null ? 1e9 : b.end));
    // 暂停在 0 的新时间线可能还没把 0 秒的 set 渲染进 DOM；先到极小正时间再回 0。
    tl.seek(1e-6, false);
    tl.seek(0, false);

    const plateEls = [...doc.querySelectorAll(".plate")];
    const pages = plateEls.map((el, i) => {
      const idx = addEl(el, "page");
      return {
        index: i, idx: idx, el: el, transition: el.getAttribute("data-transition") || "",
        transition_duration: Number(el.getAttribute("data-transition-duration")) || 0.45,
        data_dir: el.getAttribute("data-transition-distance") ? Number(el.getAttribute("data-transition-distance")) : 140,
      };
    });
    const annos = [];
    for (const el of doc.querySelectorAll("[data-annot]")) {
      const type = el.getAttribute("data-annot") || "unknown";
      const targetSel = el.getAttribute("data-target") || "";
      let target = null;
      if (targetSel) { try { target = doc.querySelector(targetSel); } catch (e) { target = null; } }
      const pageEl = el.closest(".plate");
      const pageIdx = pages.findIndex((p) => p.el === pageEl);
      const item = {
        index: annos.length, type: type, target_selector: targetSel,
        idx: addEl(el, "annotation"), target_idx: target ? addEl(target) : null,
        page_index: pageIdx, annot_dir: el.getAttribute("data-annot-dir") || "",
        tip_frac: parseTip(el.getAttribute("data-annot-tip")),
        at_attr: el.getAttribute("data-annot-at"),
        warning: "",
      };
      if (!["arrow", "pointer", "box", "fly"].includes(type)) item.warning = "未知 data-annot='" + type + "'";
      if (!targetSel) item.warning = item.warning || "缺少 data-target";
      else if (!target) item.warning = item.warning || ("找不到 data-target='" + targetSel + "'");
      annos.push(item);
    }
    // sampling helpers
    const init = () => {
      const recs = elements.map((item) => ({
        idx: item.idx, el: item.el, role: item.role,
        selector: selectorOf(item.el),
        id: item.el.id || "", tag: item.el.tagName.toLowerCase(),
        text: directText(item.el),
        page_index: (() => {
          const p = item.el.closest && item.el.closest(".plate");
          return p ? plateEls.indexOf(p) : -1;
        })(),
        initial_visible: false, initial_opacity: 0,
        first_visible: null, full_visible: null,
        event_count: 0, first_event: null, last_event: null,
      }));
      return recs;
    };
    const recs = init();
    tl.seek(0, false);
    for (const r of recs) {
      const v = visibleInfo(r.el);
      r.initial_opacity = v.opacity;
      r.initial_visible = v.shown && v.opacity >= 0.05;
      r.first_visible = r.initial_visible ? 0 : null;
      r.full_visible = (v.shown && v.opacity >= 0.95) ? 0 : null;
    }
    for (const r of recs) {
      const es = events.filter((e) => e.targets.includes(r.idx));
      r.event_count = es.length;
      if (es.length) {
        r.first_event = round(Math.min(...es.map((e) => e.start)));
        const ends = es.map((e) => e.end).filter((e) => e != null);
        r.last_event = ends.length ? round(Math.max(...ends)) : null;
      }
    }
    const times = new Set();
    for (let t = 0; t <= sceneDur + 1e-6; t += 0.05) times.add(round(t));
    for (const e of events) {
      if (e.start <= sceneDur) times.add(e.start);
      if (e.end != null && e.end <= sceneDur) times.add(e.end);
    }
    const sortedTimes = [...times].filter((t) => t >= 0 && t <= sceneDur).sort((a, b) => a - b);
    for (const t of sortedTimes) {
      if (t <= 0) continue;
      const pending = recs.filter((r) => r.first_visible == null || r.full_visible == null);
      if (!pending.length) break;
      tl.seek(t, false);
      for (const r of pending) {
        const v = visibleInfo(r.el);
        if (r.first_visible == null && v.shown && v.opacity >= 0.05) r.first_visible = round(t);
        if (r.full_visible == null && v.shown && v.opacity >= 0.95) r.full_visible = round(t);
      }
    }
    const pageOut = pages.map((p, i) => {
      const r = recs[p.idx];
      const start = r.first_visible == null ? (i === 0 ? 0 : null) : r.first_visible;
      const transDur = p.transition && p.transition !== "cut" ? Math.max(0, Number(p.transition_duration) || 0) : 0;
      const ready = start == null ? null : Math.max(r.full_visible == null ? start : r.full_visible, start + transDur);
      return {
        index: i, selector: r.selector,
        transition: p.transition || "", transition_duration: transDur,
        start: start, ready: ready, end: null,
        idx: p.idx,
      };
    });
    for (let i = 0; i < pageOut.length; i++) {
      let end = null;
      for (let j = i + 1; j < pageOut.length; j++) {
        if (pageOut[j].start != null && pageOut[j].start > (pageOut[i].start == null ? -1 : pageOut[i].start)) {
          end = pageOut[j].start;
          break;
        }
      }
      pageOut[i].end = end == null ? sceneDur : end;
      if (pageOut[i].start != null && pageOut[i].end < pageOut[i].start) pageOut[i].end = pageOut[i].start;
    }
    const annotationOut = [];
    for (const a of annos) {
      const r = recs[a.idx], tr = a.target_idx != null ? recs[a.target_idx] : null;
      const page = a.page_index >= 0 ? pageOut[a.page_index] : null;
      const pageEnd = page ? (page.end == null ? sceneDur : page.end) : sceneDur;
      const based = [page ? (page.ready == null ? page.start : page.ready) : 0, r.full_visible == null ? (r.first_visible == null ? 0 : r.first_visible + 0.12) : r.full_visible, tr ? (tr.full_visible == null ? (tr.first_visible == null ? 0 : tr.first_visible + 0.12) : tr.full_visible) : 0];
      let baseT = Math.max(0, ...based.filter((x) => Number.isFinite(x)));
      const at = Number(a.at_attr);
      if (a.at_attr != null && Number.isFinite(at)) baseT = at;
      baseT = clamp(baseT, 0, sceneDur);
      let aT = clamp(baseT + 0.05, 0, sceneDur);
      const endT = clamp(pageEnd, 0, sceneDur);
      if (aT > endT - 0.05) aT = Math.max(0, endT - 0.05);
      const candidates = [aT, (aT + endT) / 2, Math.max(aT, endT - 0.05)].map(round);
      const sampleTimes = [...new Set(candidates)].sort((x, y) => x - y);
      const samples = [];
      for (const t of sampleTimes) {
        tl.seek(t, false);
        const va = visibleInfo(r.el), vt = tr ? visibleInfo(tr.el) : { shown: false, opacity: 0 };
        const shown = va.shown && va.opacity >= 0.05 && vt.shown && vt.opacity >= 0.05;
        const ar = shown ? rectOf(r.el) : null, trct = shown ? rectOf(tr.el) : null;
        let tip = null;
        if (shown && ["arrow", "pointer"].includes(a.type)) {
          let dir = a.annot_dir;
          if (!dir) {
            const dx = (trct.x + trct.w / 2) - (ar.x + ar.w / 2);
            const dy = (trct.y + trct.h / 2) - (ar.y + ar.h / 2);
            dir = Math.abs(dx) >= Math.abs(dy) ? (dx >= 0 ? "right" : "left") : (dy >= 0 ? "down" : "up");
          }
          if (a.tip_frac) tip = { x: round(ar.x + ar.w * a.tip_frac.fx), y: round(ar.y + ar.h * a.tip_frac.fy) };
          else tip = edgeTip(ar, dir);
        }
        const peers = [];
        if (shown && a.type === "box") {
          const scope = r.el.closest(".plate") || doc.body;
          for (const e of scope.querySelectorAll("*")) {
            if (e === r.el || e.closest("[data-annot]") || (tr && (e === tr.el || tr.el.contains(e) || e.contains(tr.el)))) continue;
            if (!directText(e)) continue;
            const v = visibleInfo(e);
            if (!v.shown || v.opacity < 0.05) continue;
            const rr = rectOf(e);
            const ar2 = area(rr, ar);
            if (ar2 > 4) {
              const tk = { selector: selectorOf(e), text: directText(e), area: round(ar2) };
              if (!peers.some((p) => p.selector === tk.selector && p.text === tk.text)) peers.push(tk);
            }
          }
        }
        samples.push({ t_local: round(t), visible: !!shown, annot: ar, target: trct, tip: tip, peers: peers });
      }
      annotationOut.push({
        index: a.index, type: a.type, target_selector: a.target_selector,
        annot_selector: recs[a.idx].selector, target_selector_resolved: tr ? records(tr) : null,
        page_index: a.page_index, warning: a.warning,
        samples: samples,
      });
    }
    function records(r) { return r ? r.selector : null; }
    out.scenes.push({
      scene: host.scene, host: host.id, comp: host.comp,
      timeline_duration: round(tl.totalDuration ? tl.totalDuration() : 0),
      events: events, object_events: objectEvents,
      elements: recs.map((r) => ({
        idx: r.idx, selector: r.selector, id: r.id, tag: r.tag, text: r.text,
        role: r.role, page_index: r.page_index,
        initial_visible: r.initial_visible, initial_opacity: r.initial_opacity,
        first_visible: r.first_visible, full_visible: r.full_visible,
        event_count: r.event_count, first_event: r.first_event, last_event: r.last_event,
      })),
      pages: pageOut,
      annotations: annotationOut,
      warnings: baseOut.warnings,
      missing: null,
    });
  }
  out.audio = [...document.querySelectorAll("#stage > audio.clip")].map((a) => ({
    id: a.id || "", src: a.getAttribute("src") || "",
    start: round(Number(a.dataset.start) || 0), dur: round(Number(a.dataset.duration) || 0),
  }));
  return out;
}
"""


def capture(project, preview=None, browser=None):
    """Open preview.html and read every scene's live GSAP timeline."""
    project, timing_path, series_path, index_path = _timing_paths(project)
    timing = json.loads(timing_path.read_text(encoding="utf-8"))
    index = index_path.read_text(encoding="utf-8")
    preview = Path(preview or project / "preview.html").resolve()
    if not preview.is_file():
        raise RuntimeError(f"找不到 {preview}；先在项目目录运行 vk preview（或 vk timeline）")
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        raise RuntimeError("缺少 Playwright：先 pip install playwright；运行时用本机 Chrome/Edge，不必下载浏览器（也可设 EVG_BROWSER）")
    width, height, fps = _read_index(index, timing)
    hosts = _hosts(index, timing)
    with sync_playwright() as pw:
        launch_args = {"headless": True}
        if browser:
            launch_args["executable_path"] = browser
        else:
            found = find_browser()
            if found:
                launch_args["executable_path"] = found
        try:
            br = pw.chromium.launch(**launch_args)
        except Exception as e:
            raise RuntimeError(
                "无法启动 Chromium（" + str(e).splitlines()[0] + "）；请安装 Chrome/Edge，或设 EVG_BROWSER，或运行 playwright install chromium"
            )
        try:
            page = br.new_page(viewport={"width": width + 20, "height": height + 80})
            page.goto(preview.as_uri(), wait_until="load")
            page.wait_for_function("() => document.body && document.body.dataset.ready === '1'", timeout=60000)
            data = page.evaluate(CAPTURE_JS, {"hosts": hosts, "width": width, "height": height})
        finally:
            br.close()
    return data, {"width": width, "height": height, "fps": fps}, hosts


def _r3(v):
    try:
        return round(float(v), 3)
    except (TypeError, ValueError):
        return None


def _add_t(v, t0):
    return None if v is None else round(float(v) + t0, 3)


def assemble_ir(project, timing, captured, meta, hosts, src_hash=None):
    """Combine authored timing and captured browser data into the IR."""
    project = Path(project).resolve()
    t0_by_scene = {s.get("id"): float(s.get("t0", 0)) for s in timing.get("scenes", [])}
    cap_by_scene = {}
    for s in captured.get("scenes", []):
        cap_by_scene[s.get("scene")] = s
    scenes = []
    warnings = []
    for sc in timing.get("scenes", []):
        sid = sc.get("id")
        t0 = float(sc.get("t0", 0))
        dur = float(sc.get("dur", 0))
        cap = cap_by_scene.pop(sid, None)
        if cap is None:
            warnings.append(f"场景 {sid} 没有浏览器时间线")
            scenes.append({
                "id": sid, "name": sc.get("name", ""), "t0": _r3(t0), "dur": _r3(dur),
                "end": _r3(t0 + dur), "host": None, "comp": None, "timeline_duration": None,
                "events": [], "elements": [], "pages": [], "annotations": [],
                "warnings": ["没有浏览器时间线"], "missing": "scene",
            })
            continue
        local_events = []
        for ev in cap.get("events", []):
            local_events.append({
                "start": _r3(float(ev.get("start", 0)) + t0),
                "end": None if ev.get("end") is None else _r3(float(ev["end"]) + t0),
                "targets": ev.get("targets", []),
                "props": ev.get("props", {}),
                "non_dom": ev.get("non_dom", 0),
                "repeat": ev.get("repeat"),
            })
        local_elements = []
        for el in cap.get("elements", []):
            local_elements.append({
                "idx": el.get("idx"), "selector": el.get("selector", ""), "id": el.get("id", ""),
                "tag": el.get("tag", ""), "text": el.get("text", ""), "role": el.get("role", "target"),
                "page_index": el.get("page_index", -1),
                "initial_visible": bool(el.get("initial_visible")),
                "initial_opacity": el.get("initial_opacity", 0),
                "first_visible": _add_t(el.get("first_visible"), t0),
                "full_visible": _add_t(el.get("full_visible"), t0),
                "event_count": el.get("event_count", 0),
                "first_event": _add_t(el.get("first_event"), t0),
                "last_event": _add_t(el.get("last_event"), t0),
            })
        local_pages = []
        for pg in cap.get("pages", []):
            local_pages.append({
                "index": pg.get("index"), "selector": pg.get("selector", ""),
                "transition": pg.get("transition", ""),
                "transition_duration": pg.get("transition_duration", 0),
                "start": _add_t(pg.get("start"), t0),
                "ready": _add_t(pg.get("ready"), t0),
                "end": _add_t(pg.get("end"), t0),
            })
        local_ann = []
        for a in cap.get("annotations", []):
            samples = []
            for sm in a.get("samples", []):
                samples.append({
                    "t": _add_t(sm.get("t_local"), t0),
                    "visible": bool(sm.get("visible")),
                    "annot": sm.get("annot"), "target": sm.get("target"),
                    "tip": sm.get("tip"), "peers": sm.get("peers", []),
                })
            local_ann.append({
                "index": a.get("index"), "type": a.get("type", ""),
                "target_selector": a.get("target_selector", ""),
                "annot_selector": a.get("annot_selector", ""),
                "target_selector_resolved": a.get("target_selector_resolved"),
                "page_index": a.get("page_index", -1),
                "warning": a.get("warning", ""), "samples": samples,
            })
        miss = cap.get("missing")
        warnings += [f"{sid}: {x}" for x in cap.get("warnings", [])]
        if miss:
            warnings.append(f"场景 {sid} 缺少 {miss}")
        scenes.append({
            "id": sid, "name": sc.get("name", ""), "t0": _r3(t0), "dur": _r3(dur),
            "end": _r3(t0 + dur), "host": cap.get("host"), "comp": cap.get("comp"),
            "timeline_duration": cap.get("timeline_duration"),
            "events": local_events, "elements": local_elements,
            "pages": local_pages, "annotations": local_ann,
            "warnings": cap.get("warnings", []),
            "missing": miss, "object_events": cap.get("object_events", 0),
        })
    for sid in cap_by_scene:
        warnings.append(f"浏览器里多出场景 {sid}（不在 timing.json）")
    try:
        total = float(timing.get("total", 0))
    except (TypeError, ValueError):
        total = 0.0
    return {
        "schema": SCHEMA, "kind": "evg-timeline-ir",
        "total": _r3(total),
        "canvas": {"width": meta.get("width"), "height": meta.get("height"), "fps": meta.get("fps")},
        "source_hash": src_hash if src_hash is not None else source_hash(project),
        "scenes": scenes,
        "lines": timing.get("lines", []),
        "audio": captured.get("audio", []),
        "warnings": warnings,
        "project": project.name,
    }


def _sheet_rows(ir):
    rows = []
    for sc in ir.get("scenes", []) if isinstance(ir, dict) else []:
        for a in sc.get("annotations", []):
            samples = [s for s in a.get("samples", []) if isinstance(s, dict)]
            if samples:
                rows.append((sc, a, samples))
    return rows


def _sheet_font(size):
    from PIL import ImageFont
    candidates = (
        r"C:\Windows\Fonts\msyh.ttc",
        r"C:\Windows\Fonts\simhei.ttf",
        "/System/Library/Fonts/PingFang.ttc",
        "/System/Library/Fonts/STHeiti Light.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    )
    for path in candidates:
        if Path(path).is_file():
            try:
                return ImageFont.truetype(path, size)
            except OSError:
                pass
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def contact_sheet(project, ir, browser=None, out=None):
    """Render each annotation's sample times and paste them into one review sheet."""
    project = Path(project).resolve()
    rows = _sheet_rows(ir)
    if not rows:
        return None
    try:
        from PIL import Image, ImageDraw
    except ImportError:
        raise RuntimeError("生成标注联系表需要 Pillow：先 pip install pillow")
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        raise RuntimeError("生成标注联系表需要 Playwright：先 pip install playwright")
    preview = project / "preview.html"
    if not preview.is_file():
        raise RuntimeError(f"找不到 {preview}；先在项目目录运行 vk preview（或 vk timeline）")
    out = Path(out).resolve() if out else project / "materials/timeline-sheet.png"
    width = (ir.get("canvas") or {}).get("width") or 1080
    height = (ir.get("canvas") or {}).get("height") or 1440
    shots = []
    with sync_playwright() as pw:
        launch_args = {"headless": True}
        found = browser or find_browser()
        if found:
            launch_args["executable_path"] = found
        try:
            br = pw.chromium.launch(**launch_args)
        except Exception as e:
            raise RuntimeError("无法启动 Chromium（" + str(e).splitlines()[0] + "）；请安装 Chrome/Edge，或设 EVG_BROWSER")
        try:
            page = br.new_page(viewport={"width": width + 40, "height": height + 120})
            page.goto(preview.as_uri(), wait_until="load")
            page.wait_for_function("() => document.body && document.body.dataset.ready === '1'", timeout=60000)
            page.evaluate("() => { const st = document.getElementById('stage'); if (st) st.style.transform = 'none'; }")
            for sc, a, samples in rows:
                row_shots = []
                for sm in samples:
                    t = float(sm.get("t", 0))
                    page.evaluate("(t) => window.dispatchEvent(new MessageEvent('message', { data: { vkSeek: t } }))", t)
                    page.wait_for_timeout(60)
                    png = page.locator("#stage").screenshot(type="png")
                    row_shots.append((t, png))
                shots.append((sc, a, row_shots))
        finally:
            br.close()
    thumb_w = 300
    thumb_h = round(thumb_w * height / width)
    gap, pad, header, caption = 8, 12, 26, 20
    cols = max(len(s) for _, _, s in shots)
    sheet_w = pad * 2 + cols * thumb_w + (cols - 1) * gap
    row_h = header + thumb_h + caption + gap
    sheet_h = pad * 2 + len(shots) * row_h
    sheet = Image.new("RGB", (sheet_w, sheet_h), (16, 17, 20))
    draw = ImageDraw.Draw(sheet)
    title_font, time_font = _sheet_font(17), _sheet_font(14)
    for r, (sc, a, row_shots) in enumerate(shots):
        y0 = pad + r * row_h
        label = f"{sc.get('id', '?')} · {a.get('type', '?')} · {a.get('annot_selector', '?')} → {a.get('target_selector', '?')}"
        if a.get("warning"):
            label += " · " + str(a["warning"])
        draw.text((pad, y0 + 3), label, fill=(240, 240, 240), font=title_font)
        for c, (t, png) in enumerate(row_shots):
            x = pad + c * (thumb_w + gap)
            y = y0 + header
            image = Image.open(io.BytesIO(png)).convert("RGB")
            image.thumbnail((thumb_w, thumb_h), Image.LANCZOS)
            sheet.paste(image, (x, y))
            draw.text((x, y + thumb_h + 3), f"t={t:.2f}s", fill=(190, 190, 190), font=time_font)
    out.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out, "PNG")
    return out


def build_ir(project, preview=None, browser=None, write=True, sheet=None):
    project, timing_path, series_path, index_path = _timing_paths(project)
    timing = json.loads(timing_path.read_text(encoding="utf-8"))
    captured, meta, hosts = capture(project, preview=preview, browser=browser)
    ir = assemble_ir(project, timing, captured, meta, hosts)
    if sheet is not False:
        try:
            sheet_path = contact_sheet(project, ir, browser=browser)
            if sheet_path:
                ir["sheet"] = sheet_path.relative_to(project).as_posix()
        except Exception as e:
            ir.setdefault("warnings", []).append("联系表生成失败：" + str(e))
    if write:
        out = project / IR_PATH
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(ir, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return ir


def main(argv=None):
    ap = argparse.ArgumentParser(description="生成 materials/timeline.json 运行时时间线 IR")
    ap.add_argument("project", nargs="?", default=".")
    ap.add_argument("--preview", help="preview.html 路径（默认项目根）")
    ap.add_argument("--browser", help="Chrome/Chromium/Edge 可执行文件")
    ap.add_argument("--no-write", action="store_true", help="只打印，不写文件")
    ap.add_argument("--no-sheet", action="store_true", help="不生成标注对照联系表")
    args = ap.parse_args(argv)
    project = Path(args.project).resolve()
    try:
        ir = build_ir(project, preview=args.preview, browser=args.browser, write=not args.no_write, sheet=not args.no_sheet)
    except RuntimeError as e:
        sys.exit("时间线 IR 失败：" + str(e))
    print(f"timeline: {len(ir['scenes'])} 幕，{sum(len(s['events']) for s in ir['scenes'])} 条事件；→ materials/timeline.json")
    if ir.get("sheet"):
        print(f"联系表：{ir['sheet']}")
    for w in ir.get("warnings", []):
        print("△", w)
    return 0


if __name__ == "__main__":
    sys.exit(main())
