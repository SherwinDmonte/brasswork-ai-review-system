// Brasswork review app: small progressive enhancements. Everything works without JavaScript;
// the server checks every rule (for example, a decline needs a reason) on its own.
(function () {
  var root = document.documentElement;

  // ---- theme: saved choice, else the system setting (runs before the page paints)
  var saved = null;
  try { saved = localStorage.getItem("bw-theme"); } catch (e) { /* storage blocked */ }
  var prefersLight = window.matchMedia && window.matchMedia("(prefers-color-scheme: light)").matches;
  root.setAttribute("data-theme", saved || (prefersLight ? "light" : "dark"));
  root.classList.remove("no-js");

  var reduceMotion = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  function onReady(fn) {
    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", fn);
    else fn();
  }

  onReady(function () {
    // ---- theme toggle
    var toggle = document.getElementById("theme-toggle");
    if (toggle) {
      toggle.addEventListener("click", function () {
        var next = root.getAttribute("data-theme") === "light" ? "dark" : "light";
        root.setAttribute("data-theme", next);
        try { localStorage.setItem("bw-theme", next); } catch (e) { /* ignore */ }
      });
    }

    // ---- count-up numbers
    function countUp(el) {
      var target = parseInt(el.getAttribute("data-count"), 10) || 0;
      if (reduceMotion || target === 0) { el.textContent = target; return; }
      var start = null, duration = 1100;
      function frame(t) {
        if (start === null) start = t;
        var k = Math.min(1, (t - start) / duration);
        el.textContent = Math.round(target * (1 - Math.pow(1 - k, 3)));
        if (k < 1) requestAnimationFrame(frame);
      }
      requestAnimationFrame(frame);
    }

    // ---- progress ring and bars (values come from data attributes; styles set through the CSSOM)
    function fillRing(el) {
      var target = parseFloat(el.getAttribute("data-percent")) || 0;
      if (reduceMotion) { el.style.setProperty("--p", target); return; }
      var start = null, duration = 1300;
      function frame(t) {
        if (start === null) start = t;
        var k = Math.min(1, (t - start) / duration);
        el.style.setProperty("--p", (target * (1 - Math.pow(1 - k, 3))).toFixed(2));
        if (k < 1) requestAnimationFrame(frame);
      }
      requestAnimationFrame(frame);
    }
    function fillBar(el) {
      var value = parseFloat(el.getAttribute("data-value")) || 0;
      var max = parseFloat(el.getAttribute("data-max")) || 1;
      el.style.width = Math.max(2, (100 * value) / max) + "%";
    }

    // ---- reveal on scroll, and start the animations when visible
    var animated = document.querySelectorAll(".reveal, [data-count], [data-percent], .bar-fill");
    function activate(el) {
      if (el.classList.contains("reveal")) el.classList.add("in");
      if (el.hasAttribute("data-count")) countUp(el);
      if (el.hasAttribute("data-percent")) fillRing(el);
      if (el.classList.contains("bar-fill")) fillBar(el);
    }
    if ("IntersectionObserver" in window && !reduceMotion) {
      var observer = new IntersectionObserver(function (entries) {
        entries.forEach(function (entry) {
          if (entry.isIntersecting) { activate(entry.target); observer.unobserve(entry.target); }
        });
      }, { threshold: 0.15 });
      animated.forEach(function (el, i) {
        if (el.classList.contains("reveal")) el.style.transitionDelay = Math.min(i * 40, 400) + "ms";
        observer.observe(el);
      });
      // safety net: never leave content hidden or numbers unset if the observer or frames don't run
      setTimeout(function () {
        animated.forEach(function (el) {
          if (el.classList.contains("reveal")) el.classList.add("in");
          if (el.hasAttribute("data-count")) el.textContent = parseInt(el.getAttribute("data-count"), 10) || 0;
          if (el.hasAttribute("data-percent")) el.style.setProperty("--p", parseFloat(el.getAttribute("data-percent")) || 0);
          if (el.classList.contains("bar-fill")) fillBar(el);
        });
      }, 2500);
    } else {
      animated.forEach(activate);
    }

    // ---- whole table rows open the application (the ID cell stays a normal link)
    document.querySelectorAll("tr[data-href]").forEach(function (row) {
      row.addEventListener("click", function (event) {
        if (event.target.closest("a, button, input, select, label")) return;
        window.location.href = row.getAttribute("data-href");
      });
    });

    // ---- toasts fade away
    document.querySelectorAll(".toast").forEach(function (toast) {
      setTimeout(function () {
        toast.classList.add("leaving");
        setTimeout(function () { toast.remove(); }, 400);
      }, 4500);
    });

    // ---- decision form: a decline needs a reason (the server checks this too)
    var form = document.getElementById("decision-form");
    var reason = document.getElementById("reason");
    function updateReason() {
      if (!form || !reason) return;
      var chosen = form.querySelector("input[name=decision]:checked");
      var needs = !!chosen && chosen.value === "decline";
      reason.required = needs;
      form.classList.toggle("needs-reason", needs);
    }
    if (form) { form.addEventListener("change", updateReason); updateReason(); }

    // ---- keyboard shortcuts: "/" search, 1-3 pick a decision, "n" next undecided
    document.addEventListener("keydown", function (event) {
      var tag = (event.target.tagName || "").toLowerCase();
      if (tag === "input" || tag === "textarea" || tag === "select" || event.ctrlKey || event.metaKey || event.altKey) return;
      if (event.key === "/") {
        var search = document.getElementById("q");
        if (search) { event.preventDefault(); search.focus(); search.select(); }
      } else if (form && /^[123]$/.test(event.key)) {
        var options = form.querySelectorAll("input[name=decision]");
        var option = options[parseInt(event.key, 10) - 1];
        if (option) { option.checked = true; option.focus(); updateReason(); }
      } else if (event.key === "n") {
        var next = document.getElementById("next-undecided");
        if (next) window.location.href = next.getAttribute("href");
      }
    });
  });
})();
