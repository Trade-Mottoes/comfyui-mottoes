import { app } from "../../scripts/app.js";

// Canvas passthrough: hold Space to pan from anywhere, and keep the wheel sane
// over DOM-widget nodes.
//
// Moved here from the standalone `comfyui-canvas-passthrough` pack on Arch.
//
// What LiteGraph does on its own (frontend 1.59):
//   * Space-to-pan lives in LGraphCanvas.processKey. Space keydown remembers the
//     current read_only and sets it true. Space keyup restores the remembered
//     value. read_only is the "left-drag pans" state, and DomWidget.vue drops
//     pointer-events on DOM widgets while the canvas is read_only.
//   * keydown is bound to the <canvas> element and keyup to the document. So
//     Space-to-pan only starts while the canvas holds focus. Click into a node's
//     UI and it stops working.
//   * The wheel handler is bound to the <canvas> element only. A wheel over a
//     DOM widget never reaches it, unless the widget forwards it (the stock
//     multiline textarea does).
//
// 1. Space from anywhere. LiteGraph owns read_only. Nothing here sets it
//    around a Space press. A Space keydown that LiteGraph didn't see (focus was
//    outside the canvas) is handed to canvas.processKey in the window's bubble
//    phase, after every other listener has had its chance to claim Space.
//    The earlier version set read_only itself in the capture phase, before
//    LiteGraph. LiteGraph then remembered `true` as the state to restore, so
//    keyup put it straight back and the grab never let go.
//
// 2. Wheel over a node's UI (a DOM widget in the legacy renderer, any node
//    under Nodes 2.0). One gesture has one owner, latched for the whole
//    gesture, macOS momentum included:
//      - Something under the cursor that can scroll along the gesture's axis
//        (a long textarea) owns it, focused or not. It scrolls, and stops at
//        its ends: the wheel never spills over into a zoom or a pan.
//      - Otherwise the canvas owns it, via canvas.processMouseWheel. Whether
//        that zooms or pans is the Comfy.Canvas.MouseWheelScroll setting.
//      - Ctrl/Cmd+wheel (and a trackpad pinch, which arrives as Ctrl+wheel)
//        always goes to the canvas.
//
// Arrow-key panning and the passthrough toggle are commands with NO default
// keybinding. Bind them in Settings > Keybindings.

const PASSTHROUGH_CLASS = "cp-passthrough";
const PAN_STEP = 60; // screen px per arrow press, before scale correction
const LATCH_MS = 250; // a gap this long in the wheel stream starts a new gesture
const LINE_PX = 16; // WheelEvent.DOM_DELTA_LINE to pixels

let toggledOn = false;
let restoreReadOnly = false;

function injectStyles() {
  if (document.getElementById("cp-styles")) return;
  const style = document.createElement("style");
  style.id = "cp-styles";
  // !important because DomWidget.vue writes pointer-events as an inline style.
  style.textContent = `
    body.${PASSTHROUGH_CLASS} .dom-widget,
    body.${PASSTHROUGH_CLASS} .dom-widget * { pointer-events: none !important; }
    body.${PASSTHROUGH_CLASS} #graph-canvas { cursor: grab !important; }
    body.${PASSTHROUGH_CLASS} #graph-canvas:active { cursor: grabbing !important; }
  `;
  document.head.appendChild(style);
}

// The body class follows the canvas's read_only, whoever set it.
function syncPassthroughClass() {
  document.body.classList.toggle(PASSTHROUGH_CLASS, !!app?.canvas?.read_only);
}

// The toggle command. Space while toggled on is fine: LiteGraph remembers
// `true` and restores `true`.
function setToggled(on) {
  const canvas = app?.canvas;
  if (!canvas || on === toggledOn) return;
  toggledOn = on;
  if (on) {
    restoreReadOnly = canvas.read_only;
    canvas.read_only = true;
  } else {
    canvas.read_only = restoreReadOnly;
  }
  syncPassthroughClass();
  canvas.setDirty(true, true);
}

// LiteGraph's keyup can go missing: focus loss, or a keyup aimed at an <input>
// (ComfyUI's processKey wrapper drops those). Release the grab ourselves.
function releaseSpace() {
  const canvas = app?.canvas;
  if (!canvas?._spaceKeyHeld) return;
  canvas.processKey(new KeyboardEvent("keyup", { key: " ", code: "Space" }));
  syncPassthroughClass();
}

function eventTarget(e) {
  return e.composedPath?.()[0] ?? e.target;
}

// Space must still type a space, activate a focused button, and tick a checkbox.
function isInteractiveTarget(el) {
  if (!el || el.nodeType !== 1) return false;
  const tag = el.tagName;
  if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || tag === "BUTTON") return true;
  if (el.isContentEditable) return true;
  return el.closest?.('[role="button"], [role="textbox"], [contenteditable="true"]') != null;
}

const SCROLLY = /(auto|scroll|overlay)/;

// Can `el` scroll along this axis at all? Room left doesn't matter: a box at
// its end still owns the gesture, so the wheel stops instead of spilling over.
function canScroll(el, vertical) {
  const overflow = vertical
    ? el.scrollHeight > el.clientHeight + 1
    : el.scrollWidth > el.clientWidth + 1;
  if (!overflow) return false;
  if (el.tagName === "TEXTAREA") return true;
  const s = getComputedStyle(el);
  return SCROLLY.test(vertical ? s.overflowY : s.overflowX);
}

function scrollerFor(target, root, vertical) {
  for (let el = target; el && el.nodeType === 1; el = el.parentElement) {
    if (canScroll(el, vertical)) return el;
    if (el === root) break;
  }
  return null;
}

function panBy(dx, dy) {
  const canvas = app?.canvas;
  if (!canvas) return;
  const { ds } = canvas;
  ds.offset[0] -= (dx * PAN_STEP) / ds.scale;
  ds.offset[1] -= (dy * PAN_STEP) / ds.scale;
  canvas.setDirty(true, true);
}

// ---- 2. Wheel ----------------------------------------------------------------

const CANVAS = "canvas";
let latch = null; // { owner: Element | CANVAS, t: number }

function onWheel(e) {
  const canvas = app?.canvas;
  if (!canvas) return;
  const now = performance.now();
  const target = eventTarget(e);
  // A legacy-renderer DOM widget, or a whole node under Nodes 2.0.
  const root = target?.closest?.(".dom-widget, .lg-node");
  const vueNode = !!root?.classList.contains("lg-node");

  if (e.ctrlKey || e.metaKey) {
    // Pinch / Ctrl-wheel is always a canvas gesture. Nodes 2.0 already sends it
    // there (core's isCanvasGestureWheel); a legacy DOM widget doesn't.
    latch = null;
    if (!root || vueNode) return;
    e.preventDefault();
    e.stopPropagation();
    canvas.processMouseWheel(e);
    return;
  }

  const vertical = Math.abs(e.deltaY) >= Math.abs(e.deltaX);
  const scroller = root ? scrollerFor(target, root, vertical) : null;
  let owner = latch && now - latch.t < LATCH_MS ? latch.owner : null;
  if (owner && owner !== CANVAS && !owner.isConnected) owner = null;
  owner ??= scroller || CANVAS;
  latch = { owner, t: now };

  if (owner === CANVAS) {
    if (!root) return; // over the canvas itself: LiteGraph has it
    // Nothing scrollable under a Nodes 2.0 node: core forwards the wheel to the
    // canvas itself, or keeps it for a data-capture-wheel viewport (Load 3D).
    if (vueNode && !scroller) return;
    e.preventDefault();
    e.stopPropagation();
    canvas.processMouseWheel(e);
    return;
  }

  // Scroll the owner by hand. It keeps the gesture even if the canvas or the
  // cursor moves off it, and nothing past its ends reaches the canvas.
  e.preventDefault();
  e.stopPropagation();
  const k = e.deltaMode === 1 ? LINE_PX : e.deltaMode === 2 ? owner.clientHeight : 1;
  owner.scrollTop += e.deltaY * k;
  owner.scrollLeft += e.deltaX * k;
}

function install() {
  injectStyles();

  // ---- 1. Space from anywhere ------------------------------------------------
  // Bubble phase on window, so this runs last. If the canvas had focus,
  // LiteGraph already handled the keydown and stopped it, so it never gets here.
  window.addEventListener("keydown", (e) => {
    if (e.key !== " " || e.ctrlKey || e.metaKey || e.altKey) return;
    if (e.defaultPrevented || isInteractiveTarget(eventTarget(e))) return;
    const canvas = app?.canvas;
    if (!canvas?.graph) return;
    e.preventDefault(); // otherwise the page tries to scroll
    canvas.processKey(e);
  });

  // LiteGraph handles keyup itself (document, capture). This is the safety net
  // for when that keyup never reaches it.
  window.addEventListener("keyup", (e) => {
    if (e.key === " ") setTimeout(releaseSpace, 0);
  });
  window.addEventListener("blur", releaseSpace);
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) releaseSpace();
  });

  app.canvas?.canvas?.addEventListener("litegraph:read-only-changed", syncPassthroughClass);

  // ---- 2. Wheel ----------------------------------------------------------------
  window.addEventListener("wheel", onWheel, { capture: true, passive: false });
}

app.registerExtension({
  name: "Mottoes.CanvasPassthrough",
  commands: [
    {
      id: "mottoes.canvas.passthrough.toggle",
      label: "Canvas passthrough: toggle (click through node UIs)",
      function: () => setToggled(!toggledOn),
    },
    { id: "mottoes.canvas.pan.left", label: "Canvas: pan left", function: () => panBy(-1, 0) },
    { id: "mottoes.canvas.pan.right", label: "Canvas: pan right", function: () => panBy(1, 0) },
    { id: "mottoes.canvas.pan.up", label: "Canvas: pan up", function: () => panBy(0, -1) },
    { id: "mottoes.canvas.pan.down", label: "Canvas: pan down", function: () => panBy(0, 1) },
  ],
  setup() {
    install();
  },
});
