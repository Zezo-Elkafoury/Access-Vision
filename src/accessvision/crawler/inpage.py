"""JavaScript injected into every page, and why.

Injected as a Playwright *init* script so it runs before any page script:

1. Determinism CSS - kill animations and transitions and hide the caret, so a
   screenshot taken now looks like a screenshot taken in a week.
2. ``window.__av`` - element identity helpers. Selectors and keys must be
   computed in the page, because only the page knows about shadow roots and
   layout.
"""

from __future__ import annotations

import json

DETERMINISM_CSS = """
*, *::before, *::after {
  animation-duration: 0s !important;
  animation-delay: 0s !important;
  animation-iteration-count: 1 !important;
  transition-duration: 0s !important;
  transition-delay: 0s !important;
  caret-color: transparent !important;
  scroll-behavior: auto !important;
}
"""

_HELPERS = """
(() => {
  const css = __CSS__;

  const AV = {
    // Ids that look generated are worse than no id at all: they change on
    // every render and would make every issue look new on the next scan.
    isStableId(value) {
      if (!value) return false;
      if (/[0-9a-f]{8,}/i.test(value)) return false;
      if (/:r[0-9a-z]+:/i.test(value)) return false;
      if (/(mui|radix|headlessui|react-select|ant)-?\\d+/i.test(value)) return false;
      if (/^\\d/.test(value)) return false;
      if (value.length > 60) return false;
      return true;
    },

    testId(el) {
      return el.getAttribute("data-testid")
        || el.getAttribute("data-test")
        || el.getAttribute("data-qa");
    },

    // Approximate accessible name, used only when the spec implementation is
    // unavailable. The vendored dom-accessibility-api bundle is injected into
    // every context, so in practice this fallback is for debugging.
    name(el) {
      const api = window.DomAccessibilityAPI;
      if (api && typeof api.computeAccessibleName === "function") {
        try {
          const value = (api.computeAccessibleName(el) || "").trim();
          if (value) return value.replace(/\\s+/g, " ").slice(0, 80);
        } catch (error) {
          // fall through to the approximation
        }
      }
      const label = (el.getAttribute("aria-label") || "").trim();
      if (label) return label;
      const labelledBy = el.getAttribute("aria-labelledby");
      if (labelledBy) {
        const text = labelledBy.split(/\\s+/)
          .map((id) => {
            const target = document.getElementById(id);
            return target ? target.textContent || "" : "";
          })
          .join(" ")
          .trim();
        if (text) return text;
      }
      const alt = (el.getAttribute("alt") || "").trim();
      if (alt) return alt;
      const title = (el.getAttribute("title") || "").trim();
      if (title) return title;
      return (el.textContent || "").trim().replace(/\\s+/g, " ").slice(0, 80);
    },

    role(el) {
      const explicit = (el.getAttribute("role") || "").trim();
      if (explicit) return explicit.split(/\\s+/)[0];
      const tag = el.tagName.toLowerCase();
      const implicit = {
        a: "link", button: "button", img: "img", select: "combobox",
        textarea: "textbox", nav: "navigation", main: "main", header: "banner",
        footer: "contentinfo", h1: "heading", h2: "heading", h3: "heading",
        h4: "heading", h5: "heading", h6: "heading", ul: "list", li: "listitem",
        table: "table", form: "form",
      };
      if (tag === "input") {
        const type = (el.getAttribute("type") || "text").toLowerCase();
        if (type === "checkbox") return "checkbox";
        if (type === "radio") return "radio";
        if (type === "submit" || type === "button") return "button";
        if (type === "search") return "searchbox";
        return "textbox";
      }
      return implicit[tag] || tag;
    },

    path(el) {
      const parts = [];
      let node = el;
      let depth = 0;
      while (node && node.nodeType === 1 && depth < 5) {
        if (AV.isStableId(node.id)) {
          parts.unshift("#" + node.id);
          break;
        }
        const testId = AV.testId(node);
        if (testId) {
          parts.unshift("[data-testid=\\"" + testId + "\\"]");
          break;
        }
        let segment = node.tagName.toLowerCase();
        const classes = Array.from(node.classList || []).slice(0, 2);
        if (classes.length) segment += "." + classes.join(".");
        const parent = node.parentElement;
        if (parent) {
          const sameTag = Array.from(parent.children).filter(
            (child) => child.tagName === node.tagName
          );
          if (sameTag.length > 1) {
            segment += ":nth-of-type(" + (sameTag.indexOf(node) + 1) + ")";
          }
        }
        parts.unshift(segment);
        node = parent;
        depth += 1;
      }
      return parts.join(" > ");
    },

    selector(el) {
      return AV.path(el);
    },

    // The stable identity of an element across scans. Precedence deliberately
    // favours things a developer controls over things a framework generates.
    key(el) {
      if (AV.isStableId(el.id)) return "id:" + el.id;
      const testId = AV.testId(el);
      if (testId) return "testid:" + testId;
      const role = AV.role(el);
      const name = AV.name(el).toLowerCase();
      if (role && name) return "role:" + role + "|" + name;
      return "path:" + AV.path(el);
    },
  };

  window.__av = AV;

  const applyDeterminism = () => {
    const style = document.createElement("style");
    style.setAttribute("data-accessvision", "determinism");
    style.textContent = css;
    (document.head || document.documentElement).appendChild(style);
  };
  if (document.documentElement) {
    applyDeterminism();
  } else {
    document.addEventListener("DOMContentLoaded", applyDeterminism, { once: true });
  }
})();
"""

INIT_SCRIPT = _HELPERS.replace("__CSS__", json.dumps(DETERMINISM_CSS))

# Resolves once the document has stopped changing for `quietMs`, with a hard
# cap so a page with a spinner never blocks a scan.
SETTLE_JS = """
async (quietMs) => {
  const cap = Math.max(2000, quietMs * 6);
  return await new Promise((resolve) => {
    let idleTimer = null;
    let hardTimer = null;
    let done = false;

    const finish = (reason) => {
      if (done) return;
      done = true;
      if (idleTimer) clearTimeout(idleTimer);
      if (hardTimer) clearTimeout(hardTimer);
      observer.disconnect();
      resolve(reason);
    };

    const observer = new MutationObserver(() => {
      if (done) return;
      if (idleTimer) clearTimeout(idleTimer);
      idleTimer = setTimeout(() => finish("idle"), quietMs);
    });

    observer.observe(document.documentElement, {
      subtree: true,
      childList: true,
      attributes: true,
      characterData: true,
    });

    idleTimer = setTimeout(() => finish("idle"), quietMs);
    hardTimer = setTimeout(() => finish("cap"), cap);
  });
}
"""

# Resolve axe targets back to live elements and compute their identity.
RESOLVE_TARGETS_JS = """
(targets) => targets.map((target) => {
  try {
    const first = Array.isArray(target) ? target[0] : target;
    const el = typeof first === "string" ? document.querySelector(first) : null;
    if (!el) return null;
    return { selector: window.__av.selector(el), key: window.__av.key(el) };
  } catch (error) {
    return null;
  }
})
"""
