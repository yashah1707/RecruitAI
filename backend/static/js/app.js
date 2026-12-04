/* RecruitAI: the small amount of script the pages share. Nothing here decides anything or changes what a form sends;
   every page works with scripts turned off, only less comfortably. */
(function () {
  "use strict";
  var doc = document, body = doc.body;
  function all(sel, root) { return Array.prototype.slice.call((root || doc).querySelectorAll(sel)); }
  function icon(name) { return '<svg class="icon" aria-hidden="true" focusable="false"><use href="#i-' + name + '"></use></svg>'; }

  /* --- confirm dialog ------------------------------------------------------
     A form or a submit button marked data-confirm asks first, saying what will happen. Saying yes sends the very
     same form with the very same button; nothing about the request changes. */
  var dialog = doc.getElementById("confirm");
  function ask(opts) {
    return new Promise(function (resolve) {
      if (!dialog || typeof dialog.showModal !== "function") { resolve(window.confirm(opts.title + "\n\n" + opts.text)); return; }
      dialog.querySelector("[data-title]").textContent = opts.title;
      dialog.querySelector("[data-text]").textContent = opts.text;
      var yes = dialog.querySelector("[data-yes]");
      yes.textContent = opts.action;
      yes.className = opts.danger ? "danger solid" : "";
      dialog.returnValue = "";
      dialog.addEventListener("close", function done() {
        dialog.removeEventListener("close", done);
        resolve(dialog.returnValue === "yes");
      });
      dialog.showModal();
      dialog.querySelector("[data-no]").focus();  // the safe answer is the one under the finger
    });
  }

  /* --- forms: ask where asked to, send once, show that it is on its way ---- */
  doc.addEventListener("submit", function (e) {
    var form = e.target, by = e.submitter || null;
    var source = by && by.dataset.confirm ? by : (form.dataset.confirm ? form : null);
    if (source && !form._agreed) {
      e.preventDefault();
      ask({
        title: source.dataset.confirmTitle || "Are you sure?",
        text: source.dataset.confirm,
        action: source.dataset.confirmAction || (by ? by.textContent.trim() : "Yes, go ahead"),
        danger: source.dataset.confirmTone !== "plain"
      }).then(function (ok) {
        if (!ok) { return; }
        form._agreed = true;
        if (form.requestSubmit) { form.requestSubmit(by || undefined); } else { form.submit(); }
      });
      return;
    }
    if (form.method === "dialog") { return; }
    if (form.dataset.sent) { e.preventDefault(); return; }
    form.dataset.sent = "1";
    form.setAttribute("aria-busy", "true");
    if (by) { by.classList.add("is-loading"); }
  });

  window.addEventListener("pageshow", function (e) {
    // Back and Forward can bring a page back exactly as it was, from the browser's memory, without asking the
    // server (some browsers do this even for pages sent "no-store"). A page shown to someone signed in must never
    // come back that way: they may have signed out since. So it is hidden and asked for again, and the server
    // answers with the page if they are still signed in and with the sign-in page if they are not.
    if (e.persisted && body.hasAttribute("data-signed-in")) { doc.documentElement.style.visibility = "hidden"; location.reload(); return; }
    all("form[data-sent]").forEach(function (f) { delete f.dataset.sent; f.removeAttribute("aria-busy"); f._agreed = false; });
    all(".is-loading").forEach(function (b) { b.classList.remove("is-loading"); });
  });

  // A message shown once belongs to the action just taken, not to the address: refreshing or sharing the page
  // must not show it again.
  (function () {
    var here = new URL(location.href), had = false;
    ["msg", "sent", "expired", "said", "failed"].forEach(function (k) { if (here.searchParams.has(k)) { here.searchParams.delete(k); had = true; } });
    if (had) { history.replaceState(null, "", here.pathname + here.search + here.hash); }
  })();

  // While resumes are being read the page keeps itself up to date, but never under someone who is typing
  // or answering a question.
  if (body.hasAttribute("data-reading")) {
    setInterval(function () {
      var at = doc.activeElement;
      if (doc.querySelector("dialog[open]")) { return; }
      if (!at || !/^(INPUT|TEXTAREA|SELECT)$/.test(at.tagName)) { location.reload(); }
    }, 5000);
  }

  /* --- toasts: what the last action did ------------------------------------ */
  var toasts = doc.getElementById("toasts");
  function toast(node) {
    if (!toasts) { return; }
    node.classList.add("toast");
    var close = doc.createElement("button");
    close.type = "button"; close.className = "toast-x"; close.setAttribute("aria-label", "Dismiss this message");
    close.innerHTML = icon("x");
    close.addEventListener("click", function () { node.remove(); });
    node.appendChild(close);
    toasts.appendChild(node);
    // A short confirmation goes away by itself; anything longer is something to read, and stays until dismissed.
    if (node.textContent.trim().length <= 90) {
      var timer = setTimeout(function () { node.remove(); }, 7000);
      node.addEventListener("mouseenter", function () { clearTimeout(timer); });
      node.addEventListener("focusin", function () { clearTimeout(timer); });
    }
  }
  all("[data-toast]").forEach(toast);

  /* --- header: account menu and the small-screen menu ---------------------- */
  var navToggle = doc.querySelector(".navtoggle"), nav = doc.getElementById("mainnav");
  if (navToggle && nav) {
    navToggle.addEventListener("click", function () {
      var open = nav.classList.toggle("open");
      navToggle.setAttribute("aria-expanded", open ? "true" : "false");
    });
  }
  doc.addEventListener("click", function (e) {
    all("details.menu[open]").forEach(function (m) { if (!m.contains(e.target)) { m.removeAttribute("open"); } });
    if (nav && nav.classList.contains("open") && !nav.contains(e.target) && !navToggle.contains(e.target)) {
      nav.classList.remove("open"); navToggle.setAttribute("aria-expanded", "false");
    }
  });
  doc.addEventListener("keydown", function (e) {
    if (e.key !== "Escape") { return; }
    all("details.menu[open]").forEach(function (m) { m.removeAttribute("open"); var s = m.querySelector("summary"); if (s) { s.focus(); } });
    if (nav && nav.classList.contains("open")) { nav.classList.remove("open"); navToggle.setAttribute("aria-expanded", "false"); navToggle.focus(); }
  });

  /* --- password boxes: an eye inside the field ------------------------------
     It changes what is displayed on this screen and nothing else; the box is a password box again when the form is sent. */
  all("input[type=password]").forEach(function (box) {
    var wrap = doc.createElement("span");
    wrap.className = "pw";
    box.parentNode.insertBefore(wrap, box);
    wrap.appendChild(box);
    var eye = doc.createElement("button");
    eye.type = "button"; eye.className = "pw-eye";
    eye.setAttribute("aria-label", "Show password"); eye.setAttribute("aria-pressed", "false"); eye.title = "Show password";
    eye.innerHTML = icon("eye");
    eye.addEventListener("click", function (e) {
      e.preventDefault();
      var show = box.type === "password";
      box.type = show ? "text" : "password";
      eye.setAttribute("aria-pressed", show ? "true" : "false");
      eye.setAttribute("aria-label", show ? "Hide password" : "Show password"); eye.title = show ? "Hide password" : "Show password";
      eye.innerHTML = icon(show ? "eye-off" : "eye");
    });
    wrap.appendChild(eye);
    if (box.form) { box.form.addEventListener("submit", function () { box.type = "password"; }); }
    if (box.hasAttribute("autofocus")) { box.focus(); }
  });

  /* --- file drop zones: the same <input type="file">, easier to hit -------- */
  all(".dropzone").forEach(function (zone) {
    var input = zone.querySelector("input[type=file]"), list = zone.querySelector("[data-files]");
    if (!input) { return; }
    function show() {
      if (!list) { return; }
      var names = Array.prototype.map.call(input.files, function (f) { return f.name; });
      list.textContent = names.length === 0 ? "" : names.length === 1 ? names[0] : names.length + " files: " + names.join(", ");
      zone.classList.toggle("has-files", names.length > 0);
    }
    input.addEventListener("change", show);
    ["dragenter", "dragover"].forEach(function (n) { zone.addEventListener(n, function (e) { e.preventDefault(); zone.classList.add("over"); }); });
    ["dragleave", "drop"].forEach(function (n) { zone.addEventListener(n, function (e) { e.preventDefault(); zone.classList.remove("over"); }); });
    zone.addEventListener("drop", function (e) {
      if (!e.dataTransfer || !e.dataTransfer.files.length) { return; }
      try { input.files = e.dataTransfer.files; } catch (err) { return; }
      input.dispatchEvent(new Event("change", { bubbles: true }));
    });
  });

  /* --- copy to the clipboard ------------------------------------------------ */
  all("[data-copy]").forEach(function (button) {
    button.addEventListener("click", function () {
      var from = doc.querySelector(button.dataset.copy);
      if (!from) { return; }
      var text = "value" in from ? from.value : from.textContent;
      function done() {
        var was = button.innerHTML;
        button.innerHTML = icon("check") + "<span>Copied</span>";
        setTimeout(function () { button.innerHTML = was; }, 1800);
      }
      function byHand() { if (from.select) { from.select(); try { if (doc.execCommand("copy")) { done(); } } catch (err) { /* the field stays selected for Ctrl+C */ } } }
      if (navigator.clipboard && window.isSecureContext) { navigator.clipboard.writeText(text).then(done, byHand); } else { byHand(); }
    });
  });

  /* --- tables: search, filter tabs, sort ------------------------------------
     All of it works on the rows already on the page; nothing is asked of the server. */
  function visibleCount(table) {
    var rows = all("tbody tr:not(.no-match)", table), shown = rows.filter(function (r) { return !r.hidden; }).length;
    var none = table.querySelector("tr.no-match");
    if (none) { none.hidden = shown !== 0; }
    all('[data-count-for="#' + table.id + '"]').forEach(function (n) { n.textContent = shown === rows.length ? rows.length : shown + " of " + rows.length; });
  }
  function applyFilters(table) {
    var q = (table._q || "").toLowerCase(), group = table._group || "";
    all("tbody tr:not(.no-match)", table).forEach(function (row) {
      var okText = !q || row.textContent.toLowerCase().indexOf(q) !== -1;
      var okGroup = !group || (" " + (row.dataset.group || "") + " ").indexOf(" " + group + " ") !== -1;
      row.hidden = !(okText && okGroup);
    });
    visibleCount(table);
  }
  all("input[data-filter]").forEach(function (input) {
    var tables = all(input.dataset.filter);  // one table, or every table of a grouped list
    if (!tables.length) { return; }
    input.addEventListener("input", function () {
      tables.forEach(function (table) {
        table._q = input.value.trim(); applyFilters(table);
        // a group with nothing left to show steps aside while the search is on
        var group = table.closest("[data-group-of]");
        if (group) { group.hidden = !all("tbody tr:not(.no-match)", table).some(function (r) { return !r.hidden; }); }
      });
      var none = doc.querySelector('[data-none-for="' + input.dataset.filter + '"]');
      if (none) { none.hidden = tables.some(function (t) { return all("tbody tr:not(.no-match)", t).some(function (r) { return !r.hidden; }); }); }
    });
  });
  all("[data-filter-tabs]").forEach(function (bar) {
    var table = doc.querySelector(bar.dataset.filterTabs);
    if (!table) { return; }
    all("button", bar).forEach(function (tab) {
      tab.addEventListener("click", function () {
        all("button", bar).forEach(function (t) { t.setAttribute("aria-pressed", t === tab ? "true" : "false"); });
        table._group = tab.dataset.group || ""; applyFilters(table);
      });
    });
  });
  // An address ending #app-12 (a letter's Back, a merit-list link) opens that folded row.
  function openTarget() {
    var id = decodeURIComponent((location.hash || "").slice(1));
    var el = id && doc.getElementById(id);
    if (el && el.tagName === "DETAILS") {
      // ... and any fold it sits in (the Interviews tab folds its finished candidates)
      for (var p = el; p; p = p.parentElement) { if (p.tagName === "DETAILS") { p.open = true; } }
      el.scrollIntoView({block: "start"});
    }
  }
  openTarget();
  window.addEventListener("hashchange", openTarget);
  // An address such as ?show=needs (Home's "Decide them") opens the list with that filter chosen.
  (function () {
    var want = (location.search.match(/[?&]show=([a-z]+)/) || [])[1];
    if (!want) { return; }
    all("[data-filter-tabs] button").forEach(function (tab) { if (tab.dataset.group === want) { tab.click(); } });
  })();
  function cellValue(row, index, kind) {
    var cell = row.cells[index];
    if (!cell) { return kind === "text" ? "" : -Infinity; }
    var raw = cell.dataset.value !== undefined ? cell.dataset.value : cell.textContent.trim();
    if (kind === "num") { var n = parseFloat(raw.replace(/[^0-9.\-]/g, "")); return isNaN(n) ? -Infinity : n; }
    if (kind === "date") { var m = raw.match(/(\d{2})-(\d{2})-(\d{4})(?:\s+(\d{2}):(\d{2}))?/); return m ? Number(m[3] + m[2] + m[1] + (m[4] || "00") + (m[5] || "00")) : -Infinity; }
    return raw.toLowerCase();
  }
  all("table[data-sortable]").forEach(function (table) {
    all("thead th[data-sort]", table).forEach(function (th) {
      var button = doc.createElement("button");
      button.type = "button"; button.className = "sort";
      button.innerHTML = "<span>" + th.innerHTML + "</span>" + icon("sort");
      th.innerHTML = ""; th.appendChild(button);
      button.addEventListener("click", function () {
        var up = th.getAttribute("aria-sort") !== "ascending", kind = th.dataset.sort, index = th.cellIndex, tbody = table.tBodies[0];
        all("thead th[aria-sort]", table).forEach(function (o) { o.removeAttribute("aria-sort"); });
        th.setAttribute("aria-sort", up ? "ascending" : "descending");
        all("tr:not(.no-match)", tbody).map(function (row, i) { return { row: row, i: i, v: cellValue(row, index, kind) }; })
          .sort(function (a, b) { return (a.v < b.v ? -1 : a.v > b.v ? 1 : a.i - b.i) * (up ? 1 : -1); })
          .forEach(function (x) { tbody.appendChild(x.row); });
        var none = tbody.querySelector("tr.no-match"); if (none) { tbody.appendChild(none); }
      });
    });
  });

  /* --- tabs: sections of one long page ---------------------------------------
     Without scripts every section is simply on the page, one under the other. */
  all("[role=tablist]").forEach(function (list) {
    var tabs = all("[role=tab]", list);
    function pick(tab, focus) {
      tabs.forEach(function (t) {
        var on = t === tab, panel = doc.getElementById(t.getAttribute("aria-controls"));
        t.setAttribute("aria-selected", on ? "true" : "false"); t.tabIndex = on ? 0 : -1;
        if (panel) { panel.hidden = !on; }
      });
      if (focus) { tab.focus(); }
    }
    tabs.forEach(function (tab, i) {
      tab.addEventListener("click", function () { pick(tab); if (history.replaceState) { history.replaceState(null, "", "#" + tab.getAttribute("aria-controls")); } });
      tab.addEventListener("keydown", function (e) {
        if (e.key === "ArrowRight") { pick(tabs[(i + 1) % tabs.length], true); }
        if (e.key === "ArrowLeft") { pick(tabs[(i - 1 + tabs.length) % tabs.length], true); }
      });
    });
    function fromAddress() {
      var id = location.hash.slice(1), target = id && doc.getElementById(id), found = null;
      if (target) { tabs.forEach(function (t) { var p = doc.getElementById(t.getAttribute("aria-controls")); if (p && (p === target || p.contains(target))) { found = t; } }); }
      return found;
    }
    var asked = fromAddress();
    pick(asked || tabs.filter(function (t) { return t.getAttribute("aria-selected") === "true"; })[0] || tabs[0]);
    // The address named something inside a part that was not showing when the page arrived: go to it now that it is.
    if (asked) { var there = doc.getElementById(location.hash.slice(1)); if (there) { setTimeout(function () { there.scrollIntoView(); }, 0); } }
    window.addEventListener("hashchange", function () { var t = fromAddress(); if (t) { pick(t); var el = doc.getElementById(location.hash.slice(1)); if (el) { el.scrollIntoView(); } } });
  });

  /* --- print: the page as it stands, through the browser's own dialog (which also saves a PDF) --- */
  all("[data-print]").forEach(function (button) { button.hidden = false; button.addEventListener("click", function () { window.print(); }); });

  /* --- a new password: each rule ticked as it is met. Only a guide; the server decides (it also knows the name and email). --- */
  var RUNS = ["abcdefghijklmnopqrstuvwxyz", "0123456789", "qwertyuiop", "asdfghjkl", "zxcvbnm"];
  function hasRun(low) {
    return RUNS.some(function (run) {
      return [run, run.split("").reverse().join("")].some(function (seq) {
        for (var i = 0; i + 5 <= seq.length; i++) { if (low.indexOf(seq.substr(i, 5)) !== -1) { return true; } }
        return false;
      });
    });
  }
  function passwordRules(word, min) {
    var low = word.toLowerCase();
    return {
      length: word.length >= min, upper: /[A-Z]/.test(word), lower: /[a-z]/.test(word), digit: /\d/.test(word), symbol: /[^A-Za-z0-9]/.test(word),
      plain: word.length > 0 && !/(.)\1{3,}/.test(low) && !hasRun(low) && low.indexOf("recruitai") === -1 &&
             !/(^|[^a-z])(mit|adt)([^a-z]|$)/.test(low) && !/password|passw0rd|welcome|qwerty|letmein|iloveyou|admin/.test(low)
    };
  }
  all("input[data-rules]").forEach(function (box) {
    var list = doc.querySelector(box.dataset.rules), min = Number(box.getAttribute("minlength")) || 10;
    if (!list) { return; }
    function check() {
      var met = passwordRules(box.value, min);
      list.querySelectorAll("li[data-rule]").forEach(function (li) { li.classList.toggle("ok", !!met[li.dataset.rule]); });
    }
    box.addEventListener("input", check);
    check();
  });
  // "Make one for me": a strong temporary password, shown so it can be copied and passed on.
  all("[data-make-password]").forEach(function (button) {
    var box = doc.querySelector(button.dataset.makePassword);
    if (!box || !window.crypto || !window.crypto.getRandomValues) { return; }
    button.hidden = false;
    button.addEventListener("click", function () {
      var abc = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789!@#$%&*?", word, met;
      do {
        var r = new Uint32Array(16); window.crypto.getRandomValues(r); word = "";
        for (var i = 0; i < r.length; i++) { word += abc.charAt(r[i] % abc.length); }
        met = passwordRules(word, 16);
      } while (!(met.length && met.upper && met.lower && met.digit && met.symbol && met.plain));
      box.type = "text"; box.value = word;
      box.dispatchEvent(new Event("input", { bubbles: true }));
      var copy = button.parentNode.querySelector("[data-copy]");
      if (copy) { copy.hidden = false; }
    });
  });

  /* --- dialogs opened by a button (a form in a side drawer, say) ------------ */
  all("[data-open]").forEach(function (button) {
    var target = doc.querySelector(button.dataset.open);
    if (!target || typeof target.showModal !== "function") { return; }
    button.hidden = false;
    button.addEventListener("click", function () { target.showModal(); });
  });
  // A form in a dialog that was refused comes back open, with what was typed and the reason.
  all("dialog[data-open-now]").forEach(function (d) { if (typeof d.showModal === "function") { d.showModal(); } });
  all("dialog").forEach(function (d) {
    d.addEventListener("click", function (e) { if (e.target === d) { d.close(); } });  // a click on the dimmed page closes it
  });


  /* --- forms with parts shown only for some answers, and rows added one at a time ----------------
     (the application form, and the statements a candidate gives on their own page) */
  all("form").forEach(function (form) {
    if (!form.querySelector("[data-shown-when], [data-add-post]")) { return; }
      // Parts shown only for some answers: the Ph.D. details, the NET examination.
      function valueOf(name) {
        var el = form.querySelector('[name="' + name + '"]');
        if (!el) { return ""; }
        if (el.type === "radio") { var picked = form.querySelector('[name="' + name + '"]:checked'); return picked ? picked.value : ""; }
        return (el.value || "").trim();
      }
      function shownFor(box) {
        var value = valueOf(box.dataset.shownWhen), wanted = box.dataset.shownFor.split(" ");
        box.hidden = !(value && (wanted[0] === "*" || wanted.indexOf(value) !== -1));
        // A file chosen for a part that no longer applies is not sent.
        if (box.hidden) { box.querySelectorAll("input[type=file]").forEach(function (f) { f.value = ""; }); }
      }
      var boxes = form.querySelectorAll("[data-shown-when]");
      boxes.forEach(function (box) {
        form.querySelectorAll('[name="' + box.dataset.shownWhen + '"]').forEach(function (r) {
          r.addEventListener("change", function () { shownFor(box); });
          r.addEventListener("input", function () { shownFor(box); });
        });
        shownFor(box);
      });
      // Posts held: one row to begin with, and a button for each further one.
      var add = form.querySelector("[data-add-post]");
      function spare() { return form.querySelectorAll("[data-spare]"); }
      spare().forEach(function (row) { row.hidden = true; });
      if (add && spare().length) {
        add.hidden = false;
        add.addEventListener("click", function () {
          var next = spare()[0];
          if (next) { next.hidden = false; next.removeAttribute("data-spare"); var first = next.querySelector("input, select"); if (first) { first.focus(); } }
          if (!spare().length) { add.hidden = true; }
        });
      }
  });

  /* --- a department list offers only the departments of the school chosen ---- */
  // (The server refuses a mismatch either way.)
  all("select[name=school_id]").forEach(function (school) {
    var scope = school.closest(".grant-row") || school.form, department = scope && scope.querySelector("select[name=department_id]");
    if (!department) { return; }
    function narrow() {
      department.querySelectorAll("option[data-school]").forEach(function (o) {
        o.hidden = o.disabled = o.dataset.school !== school.value;
        if (o.disabled && o.selected) { department.value = ""; }
      });
    }
    school.addEventListener("change", narrow);
    narrow();
  });

  /* "Write to candidates": who a group's message reaches, counted before drafting; the picked list narrowed by
     opening and search, with a count of what is ticked; the {name} chips put into the text being typed. */
  all("form[data-write-to]").forEach(function (form) {
    var rows = Array.prototype.slice.call(form.querySelectorAll("tr[data-opening]"));
    var countBox = form.querySelector("[data-group-count]");
    function groupCount() {
      if (!countBox) { return; }
      var openings = Array.prototype.map.call(form.querySelectorAll('[name="opening_id"]:checked'), function (b) { return b.value; });
      var group = form.querySelector('select[name="group"]'), chosen = group ? group.value : "";
      if (!openings.length || !chosen) { countBox.hidden = true; return; }
      var who = rows.filter(function (r) {
        return openings.indexOf(r.dataset.opening) !== -1 && (" " + r.dataset.groups + " ").indexOf(" " + chosen + " ") !== -1;
      });
      countBox.hidden = false;
      countBox.querySelector("[data-count-words]").textContent = who.length === 0
        ? "No candidate in the openings ticked is in that group: nothing would be drafted."
        : who.length + (who.length === 1 ? " candidate will get a draft." : " candidates will get a draft, one each.");
      var list = countBox.querySelector("[data-count-list]");
      list.innerHTML = "";
      who.forEach(function (r) {
        var li = doc.createElement("li");
        li.textContent = r.dataset.name + " (" + r.dataset.ref + ")";
        list.appendChild(li);
      });
      countBox.querySelector("[data-count-list-wrap]").hidden = who.length === 0;
    }
    form.querySelectorAll('[name="opening_id"], [name="group"]').forEach(function (b) { b.addEventListener("change", groupCount); });
    groupCount();

    // The openings dropdown: closed, it names what is ticked; a click elsewhere, or Escape, closes it.
    form.querySelectorAll("[data-multi]").forEach(function (multi) {
      var words = multi.querySelector("[data-multi-words]");
      function name() {
        var ticked = multi.querySelectorAll("input:checked");
        words.textContent = ticked.length === 0 ? "Choose openings"
          : ticked.length === 1 ? ticked[0].dataset.ref : ticked.length + " openings chosen";
      }
      multi.querySelectorAll("input").forEach(function (b) { b.addEventListener("change", name); });
      doc.addEventListener("click", function (e) { if (multi.open && !multi.contains(e.target)) { multi.open = false; } });
      multi.addEventListener("keydown", function (e) {
        if (e.key === "Escape" && multi.open) { multi.open = false; multi.querySelector("summary").focus(); }
      });
      name();
    });

    var opening = form.querySelector("[data-pick-opening]"), search = form.querySelector("[data-pick-search]");
    var none = form.querySelector("[data-pick-none]"), ticked = form.querySelector("[data-picked-count]");
    function narrow() {
      var o = opening ? opening.value : "", words = search ? search.value.trim().toLowerCase() : "", shown = 0;
      rows.forEach(function (r) {
        var match = (!o || r.dataset.opening === o) && (!words || r.textContent.toLowerCase().indexOf(words) !== -1);
        var box = r.querySelector("input[type=checkbox]");
        r.hidden = !match && !(box && box.checked);  // a ticked candidate stays in view
        if (!r.hidden) { shown += 1; }
      });
      if (none) { none.hidden = shown > 0; }
    }
    function countTicked() { if (ticked) { ticked.textContent = form.querySelectorAll('[name="application_id"]:checked').length; } }
    if (opening) { opening.addEventListener("change", narrow); }
    if (search) { search.addEventListener("input", narrow); }
    form.querySelectorAll('[name="application_id"]').forEach(function (b) { b.addEventListener("change", countTicked); });
    narrow();
    countTicked();

    var typing = form.querySelector('[name="body"]');
    form.querySelectorAll('[name="subject"], [name="body"]').forEach(function (f) { f.addEventListener("focus", function () { typing = f; }); });
    form.querySelectorAll("[data-insert]").forEach(function (chip) {
      chip.addEventListener("click", function () {
        var f = typing, at = f.selectionStart || f.value.length, end = f.selectionEnd || at, text = chip.dataset.insert;
        f.value = f.value.slice(0, at) + text + f.value.slice(end);
        f.focus();
        f.setSelectionRange(at + text.length, at + text.length);
      });
    });
  });

  /* "Go back" on the refusal and error pages: offered only when the page before was one of this site's. */
  var cameFrom = doc.referrer;
  doc.querySelectorAll("[data-go-back]").forEach(function (button) {
    if (history.length < 2 || !cameFrom || cameFrom.indexOf(location.origin + "/") !== 0) { return; }
    button.hidden = false;
    button.addEventListener("click", function () { history.back(); });
  });
  /* Turning the mouse wheel over a number box that has the cursor changes its value in Chrome and Edge, so a panel member
     scrolling the page could change a mark without seeing it. The box lets go of the cursor instead and the page scrolls. */
  doc.addEventListener("wheel", function (event) {
    var box = event.target;
    if (box instanceof HTMLInputElement && box.type === "number" && doc.activeElement === box) { box.blur(); }
  }, { passive: true });
})();
