"use strict";

const REFRESH_KEY = "cf_refresh";
const state = { user: null, access: null };
const root = document.getElementById("app");
let routeToken = 0;
let toastTimer = null;

function el(tag, props, ...children) {
  const node = document.createElement(tag);
  let pendingValue = null;
  for (const [key, value] of Object.entries(props || {})) {
    if (value === undefined || value === null || value === false) continue;
    if (key === "class") node.className = value;
    else if (key === "text") node.textContent = value;
    else if (key === "value") pendingValue = value;
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else node.setAttribute(key, value === true ? "" : value);
  }
  for (const child of children.flat(Infinity)) {
    if (child === null || child === undefined || child === false) continue;
    node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  if (pendingValue !== null) node.value = pendingValue;
  return node;
}

function toast(message, isError) {
  document.querySelectorAll(".toast").forEach((n) => n.remove());
  const node = el("div", { class: "toast" + (isError ? " error" : ""), role: "status", text: message });
  document.body.append(node);
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => node.remove(), 4200);
}

class ApiError extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}

function describe(detail) {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail.map((d) => String(d.msg || "Invalid input").replace(/^Value error, /, "")).join(". ");
  }
  return "Something went wrong";
}

function rawFetch(method, path, body, access) {
  const headers = {};
  let payload;
  if (body instanceof FormData) {
    payload = body;
  } else if (body !== undefined) {
    headers["Content-Type"] = "application/json";
    payload = JSON.stringify(body);
  }
  if (access) headers.Authorization = "Bearer " + access;
  return fetch(path, { method, headers, body: payload });
}

let refreshing = null;

function refreshSession() {
  if (refreshing) return refreshing;
  const token = sessionStorage.getItem(REFRESH_KEY);
  if (!token) return Promise.resolve(false);
  refreshing = (async () => {
    try {
      const res = await rawFetch("POST", "/auth/refresh", { refresh_token: token });
      if (!res.ok) return false;
      const data = await res.json();
      state.access = data.access_token;
      sessionStorage.setItem(REFRESH_KEY, data.refresh_token);
      return true;
    } catch (error) {
      return false;
    } finally {
      refreshing = null;
    }
  })();
  return refreshing;
}

async function api(method, path, body, retry = true) {
  let res;
  try {
    res = await rawFetch(method, path, body, state.access);
  } catch (error) {
    throw new ApiError(0, "Can't reach the server. Check your connection.");
  }
  if (res.status === 401 && retry && state.access) {
    if (await refreshSession()) return api(method, path, body, false);
    signOutLocal();
    throw new ApiError(401, "Your session has expired. Please sign in again.");
  }
  if (res.status === 204) return null;
  let data = null;
  try {
    data = await res.json();
  } catch (error) {
    data = null;
  }
  if (!res.ok) throw new ApiError(res.status, describe(data && data.detail));
  return data;
}

async function guarded(button, task) {
  button.disabled = true;
  try {
    await task();
  } catch (error) {
    toast(error.message || "Something went wrong", true);
  } finally {
    button.disabled = false;
  }
}

function fmt(value) {
  return Number.isInteger(value) ? String(value) : value.toFixed(1);
}

function toDate(iso) {
  return new Date(/[zZ]|[+-]\d\d:?\d\d$/.test(iso) ? iso : iso + "Z");
}

function fmtDate(iso) {
  return toDate(iso).toLocaleString(undefined, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
}

function field(labelText, input) {
  return el("div", {}, el("label", { for: input.id, text: labelText }), input);
}

function card(...children) {
  return el("section", { class: "card" }, ...children);
}

function empty(text) {
  return el("p", { class: "empty", text });
}

function title(text) {
  return el("h1", { class: "page-title display", text });
}

function signOutLocal() {
  state.user = null;
  state.access = null;
  sessionStorage.removeItem(REFRESH_KEY);
  renderAuth();
}

async function signOut() {
  try {
    await api("POST", "/auth/logout");
  } catch (error) {
    state.access = null;
  }
  signOutLocal();
}

function renderAuth() {
  let mode = "login";
  let role = "student";
  const view = el("main", { class: "auth" });

  const draw = () => {
    const email = el("input", { id: "email", type: "email", autocomplete: "email", required: true });
    const password = el("input", {
      id: "password",
      type: "password",
      autocomplete: mode === "login" ? "current-password" : "new-password",
      required: true,
      maxlength: 128,
    });
    const name = el("input", { id: "name", type: "text", autocomplete: "name", maxlength: 120 });
    const buttons = ["student", "lecturer"].map((r) =>
      el("button", {
        type: "button",
        "aria-pressed": String(role === r),
        text: r === "student" ? "Student" : "Lecturer",
        onclick: () => {
          role = r;
          buttons.forEach((b, i) => b.setAttribute("aria-pressed", String(["student", "lecturer"][i] === role)));
        },
      })
    );
    const submit = el("button", {
      class: "btn primary block",
      type: "submit",
      text: mode === "login" ? "Sign in" : "Create account",
    });
    const form = el(
      "form",
      { class: "stack" },
      mode === "register" && field("Full name", name),
      field("Email", email),
      field("Password", password),
      mode === "register" &&
        el("p", { class: "muted small", text: "At least 10 characters, with a letter and a number." }),
      mode === "register" && el("div", { class: "seg", role: "group", "aria-label": "I am a" }, buttons),
      submit
    );
    form.addEventListener("submit", (event) => {
      event.preventDefault();
      guarded(submit, async () => {
        const credentials = { email: email.value.trim(), password: password.value };
        if (mode === "register") {
          await api("POST", "/auth/register", { ...credentials, full_name: name.value.trim(), role });
        }
        const tokens = await api("POST", "/auth/login", credentials);
        state.access = tokens.access_token;
        sessionStorage.setItem(REFRESH_KEY, tokens.refresh_token);
        state.user = await api("GET", "/auth/me");
        start();
      });
    });
    const switcher = el("button", {
      class: "link",
      type: "button",
      text: mode === "login" ? "New here? Create an account" : "Already registered? Sign in",
      onclick: () => {
        mode = mode === "login" ? "register" : "login";
        draw();
      },
    });
    view.replaceChildren(
      el("h1", { class: "display", text: "CampusFlow" }),
      el("p", { class: "muted", text: "Track your grades and study from your own notes." }),
      el("div", { class: "card stack", style: "margin-top:1.4rem" }, form, switcher)
    );
  };

  draw();
  root.replaceChildren(view);
}

const TABS = [
  ["#/home", "Home"],
  ["#/modules", "Modules"],
  ["#/notes", "Notes"],
  ["#/alerts", "Alerts"],
];

function renderShell() {
  root.replaceChildren(
    el(
      "div",
      { class: "shell" },
      el(
        "header",
        { class: "topbar" },
        el("span", { class: "brand display", text: "CampusFlow" }),
        el(
          "div",
          { class: "who" },
          el("span", { text: state.user.full_name }),
          el("button", { class: "link", type: "button", text: "Sign out", onclick: signOut })
        )
      ),
      el("main", { id: "view", tabindex: "-1" })
    ),
    el(
      "nav",
      { class: "tabs", "aria-label": "Main" },
      el(
        "div",
        { class: "tabs-inner" },
        TABS.map(([href, label]) =>
          el("a", { class: "tab", href, "data-tab": href }, label, label === "Alerts" && el("span", { id: "badge" }))
        )
      )
    )
  );
}

async function refreshBadge() {
  try {
    const notes = await api("GET", "/notifications");
    const unread = notes.filter((n) => !n.is_read).length;
    const badge = document.getElementById("badge");
    if (badge) {
      badge.className = unread ? "badge" : "";
      badge.textContent = unread ? String(unread) : "";
    }
  } catch (error) {
    return;
  }
}

const routes = [
  [/^#\/home$/, () => pageHome()],
  [/^#\/modules$/, () => pageModules()],
  [/^#\/modules\/(\d+)$/, (m) => pageModule(Number(m[1]))],
  [/^#\/notes$/, () => pageNotes()],
  [/^#\/alerts$/, () => pageAlerts()],
];

async function route() {
  if (!state.user) return;
  const hash = location.hash || "#/home";
  const view = document.getElementById("view");
  if (!view) return;
  const top = "#/" + hash.slice(2).split("/")[0];
  document.querySelectorAll(".tab").forEach((tab) => {
    if (tab.dataset.tab === top) tab.setAttribute("aria-current", "page");
    else tab.removeAttribute("aria-current");
  });
  const found = routes.map(([re, fn]) => [re.exec(hash), fn]).find(([match]) => match);
  if (!found) {
    location.hash = "#/home";
    return;
  }
  const token = ++routeToken;
  view.replaceChildren(empty("Loading..."));
  try {
    const page = await found[1](found[0]);
    if (token === routeToken) view.replaceChildren(page);
  } catch (error) {
    if (token === routeToken) view.replaceChildren(empty(error.message || "Something went wrong"));
  }
  if (token === routeToken) refreshBadge();
}

async function pageHome() {
  return state.user.role === "student" ? studentHome() : lecturerHome();
}

async function studentHome() {
  const data = await api("GET", "/dashboard/student");
  const page = el("div", {}, title("Your progress"));
  page.append(
    card(
      el("span", { class: "muted small", text: "Overall average on marked work" }),
      el(
        "div",
        { class: "hero-num display" },
        data.overall_average === null ? "-" : fmt(data.overall_average),
        data.overall_average !== null && el("small", { text: "%" })
      ),
      data.at_risk_modules.length > 0 &&
        el(
          "div",
          { class: "chips", style: "margin-top:.6rem" },
          data.at_risk_modules.map((code) => el("span", { class: "chip risk", text: code + " below " + fmt(data.at_risk_threshold) + "%" }))
        )
    )
  );
  if (data.modules.length === 0) {
    page.append(
      card(
        empty("You haven't joined any modules yet."),
        el("a", { class: "btn primary block", href: "#/modules", text: "Find your modules" })
      )
    );
    return page;
  }
  for (const m of data.modules) {
    const share = m.weight_total > 0 ? Math.min(100, (m.weight_graded / m.weight_total) * 100) : 0;
    page.append(
      card(
        el(
          "div",
          { class: "row" },
          el("div", {}, el("h3", { text: m.code }), el("span", { class: "muted small", text: m.name })),
          el("span", {
            class: "chip " + (m.at_risk ? "risk" : m.current_average !== null ? "good" : ""),
            text: m.current_average === null ? "No marks yet" : fmt(m.current_average) + "%",
          })
        ),
        el("div", { class: "bar", role: "img", "aria-label": fmt(share) + "% of the weighting is marked" }, el("span", { style: "width:" + share + "%" })),
        el("p", {
          class: "muted small",
          text: m.graded_assessments + " of " + m.total_assessments + " assessments marked, " + fmt(m.weight_graded) + "% of " + fmt(m.weight_total) + "% weighting",
        }),
        m.practice_average !== null && el("p", { class: "muted small", text: "Practice average: " + fmt(m.practice_average) + "%" }),
        el("a", { class: "link", href: "#/modules/" + m.module_id, text: "Open module" })
      )
    );
  }
  page.append(el("h2", { class: "page-title display", text: "Due in the next 14 days" }));
  if (data.upcoming_deadlines.length === 0) page.append(empty("Nothing due soon."));
  for (const d of data.upcoming_deadlines) {
    page.append(
      card(
        el("div", { class: "row" }, el("h3", { text: d.title }), el("span", { class: "chip", text: d.module_code })),
        el("span", { class: "muted small", text: "Due " + fmtDate(d.due_date) + ", worth " + fmt(d.weight) + "%" })
      )
    );
  }
  return page;
}

async function lecturerHome() {
  const data = await api("GET", "/dashboard/lecturer");
  const page = el("div", {}, title("Your modules"));
  if (data.modules.length === 0) {
    page.append(
      card(empty("You haven't created a module yet."), el("a", { class: "btn primary block", href: "#/modules", text: "Create a module" }))
    );
    return page;
  }
  for (const m of data.modules) {
    page.append(
      card(
        el("div", { class: "row" }, el("div", {}, el("h3", { text: m.code }), el("span", { class: "muted small", text: m.name }))),
        el("div", { class: "chips", style: "margin-top:.6rem" }, [
          el("span", { class: "chip", text: m.enrolled_students + " students" }),
          el("span", { class: "chip", text: m.assessments + " assessments" }),
          el("span", { class: "chip", text: fmt(m.weight_allocated) + "% weighted" }),
          el("span", { class: m.grades_entered >= m.expected_grades && m.expected_grades > 0 ? "chip good" : "chip", text: m.grades_entered + " of " + m.expected_grades + " marks entered" }),
        ]),
        el("a", { class: "link", href: "#/modules/" + m.module_id, text: "Manage module" })
      )
    );
  }
  return page;
}

function moduleCard(m, extra) {
  return card(
    el("div", { class: "row" }, el("div", {}, el("h3", { text: m.code }), el("span", { class: "muted small", text: m.name }))),
    extra,
    el("a", { class: "link", href: "#/modules/" + m.id, text: state.user.role === "lecturer" ? "Manage module" : "Open module" })
  );
}

function createModuleCard() {
  const code = el("input", { id: "mcode", maxlength: 20, autocapitalize: "characters", required: true });
  const name = el("input", { id: "mname", maxlength: 160, required: true });
  const submit = el("button", { class: "btn primary block", type: "submit", text: "Create module" });
  const form = el("form", { class: "stack" }, field("Module code, for example PROG6112", code), field("Module name", name), submit);
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    guarded(submit, async () => {
      await api("POST", "/modules", { code: code.value.trim(), name: name.value.trim() });
      toast("Module created");
      route();
    });
  });
  return card(el("h3", { text: "New module" }), form);
}

async function pageModules() {
  const mine = await api("GET", "/modules");
  const page = el("div", {}, title("Modules"));
  if (state.user.role === "lecturer") page.append(createModuleCard());
  if (mine.length === 0) page.append(card(empty(state.user.role === "lecturer" ? "No modules yet." : "You haven't joined a module yet.")));
  mine.forEach((m) => page.append(moduleCard(m)));
  if (state.user.role === "student") {
    const catalogue = await api("GET", "/modules/catalogue");
    const joined = new Set(mine.map((m) => m.id));
    const available = catalogue.filter((m) => !joined.has(m.id));
    page.append(el("h2", { class: "page-title display", text: "Available to join" }));
    if (available.length === 0) page.append(empty("No other modules are open right now."));
    for (const m of available) {
      const button = el("button", { class: "btn small", type: "button", text: "Join" });
      button.addEventListener("click", () =>
        guarded(button, async () => {
          await api("POST", "/modules/" + m.id + "/enrol");
          toast("Joined " + m.code);
          route();
        })
      );
      page.append(
        card(el("div", { class: "row" }, el("div", {}, el("h3", { text: m.code }), el("span", { class: "muted small", text: m.name })), button))
      );
    }
  }
  return page;
}

function announcementsSection(items) {
  const section = el("div", {}, el("h2", { class: "page-title display", text: "Announcements" }));
  if (items.length === 0) section.append(empty("No announcements yet."));
  items.forEach((a) =>
    section.append(
      card(el("h3", { text: a.title }), el("span", { class: "muted small", text: fmtDate(a.created_at) }), el("p", { class: "prewrap", text: a.body }))
    )
  );
  return section;
}

function studentAssessmentCard(a, official, practice) {
  const mark = official[0] ? official[0].mark : null;
  const input = el("input", {
    id: "practice-" + a.id,
    type: "number",
    inputmode: "decimal",
    min: 0,
    max: a.max_mark,
    step: "any",
    value: practice[0] ? String(practice[0].mark) : "",
  });
  const save = el("button", { class: "btn small", type: "button", text: "Save" });
  save.addEventListener("click", () =>
    guarded(save, async () => {
      if (input.value === "") throw new Error("Enter a mark first");
      await api("PUT", "/assessments/" + a.id + "/practice", { mark: Number(input.value) });
      toast("Practice mark saved");
    })
  );
  return card(
    el("div", { class: "row" }, el("h3", { text: a.title }), el("span", { class: "chip", text: fmt(a.weight) + "%" })),
    el("span", { class: "muted small", text: "Due " + fmtDate(a.due_date) + ", out of " + fmt(a.max_mark) }),
    el("p", {
      class: mark === null ? "muted" : "",
      text: mark === null ? "Not marked yet" : "Official mark: " + fmt(mark) + " / " + fmt(a.max_mark) + " (" + fmt((mark / a.max_mark) * 100) + "%)",
    }),
    el("div", { class: "mark-row" }, el("label", { for: input.id, text: "Practice mark (only you see this)" }), input, save)
  );
}

function lecturerAssessmentCard(a, students) {
  const body = el("div", {});
  const toggle = el("button", { class: "btn small", type: "button", text: "Enter marks" });
  let open = false;
  toggle.addEventListener("click", () =>
    guarded(toggle, async () => {
      if (open) {
        body.replaceChildren();
        open = false;
        toggle.textContent = "Enter marks";
        return;
      }
      if (students.length === 0) {
        body.replaceChildren(empty("No students have joined this module yet."));
      } else {
        const grades = await api("GET", "/assessments/" + a.id + "/grades");
        const existing = new Map(grades.map((g) => [g.student_id, g.mark]));
        body.replaceChildren(
          ...students.map((s) => {
            const input = el("input", {
              id: "mark-" + a.id + "-" + s.id,
              type: "number",
              inputmode: "decimal",
              min: 0,
              max: a.max_mark,
              step: "any",
              value: existing.has(s.id) ? String(existing.get(s.id)) : "",
            });
            const save = el("button", { class: "btn small", type: "button", text: "Save" });
            save.addEventListener("click", () =>
              guarded(save, async () => {
                if (input.value === "") throw new Error("Enter a mark first");
                await api("PUT", "/assessments/" + a.id + "/grades/" + s.id, { mark: Number(input.value) });
                toast("Mark saved for " + s.full_name);
              })
            );
            return el("div", { class: "mark-row" }, el("label", { for: input.id, text: s.full_name }), input, save);
          })
        );
      }
      open = true;
      toggle.textContent = "Hide marks";
    })
  );
  return card(
    el("div", { class: "row" }, el("h3", { text: a.title }), toggle),
    el("span", { class: "muted small", text: "Due " + fmtDate(a.due_date) + ", " + fmt(a.weight) + "% weighting, out of " + fmt(a.max_mark) }),
    body
  );
}

function createAssessmentCard(moduleId) {
  const name = el("input", { id: "atitle", maxlength: 160, required: true });
  const due = el("input", { id: "adue", type: "datetime-local", required: true });
  const weight = el("input", { id: "aweight", type: "number", inputmode: "decimal", min: 0, max: 100, step: "any", required: true });
  const max = el("input", { id: "amax", type: "number", inputmode: "decimal", min: 0, step: "any", value: "100", required: true });
  const submit = el("button", { class: "btn primary block", type: "submit", text: "Add assessment" });
  const form = el(
    "form",
    { class: "stack" },
    field("Title", name),
    field("Due date and time", due),
    field("Weighting (%)", weight),
    field("Maximum mark", max),
    submit
  );
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    guarded(submit, async () => {
      await api("POST", "/modules/" + moduleId + "/assessments", {
        title: name.value.trim(),
        due_date: new Date(due.value).toISOString(),
        weight: Number(weight.value),
        max_mark: Number(max.value),
      });
      toast("Assessment added, students notified");
      route();
    });
  });
  return card(el("h3", { text: "New assessment" }), form);
}

function announcementForm(moduleId) {
  const name = el("input", { id: "ntitle", maxlength: 160, required: true });
  const body = el("textarea", { id: "nbody", maxlength: 5000, required: true });
  const submit = el("button", { class: "btn primary block", type: "submit", text: "Post announcement" });
  const form = el("form", { class: "stack" }, field("Title", name), field("Message", body), submit);
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    guarded(submit, async () => {
      await api("POST", "/modules/" + moduleId + "/announcements", { title: name.value.trim(), body: body.value.trim() });
      toast("Announcement posted, students notified");
      route();
    });
  });
  return card(el("h3", { text: "New announcement" }), form);
}

async function pageModule(id) {
  const [module, assessments, announcements] = await Promise.all([
    api("GET", "/modules/" + id),
    api("GET", "/modules/" + id + "/assessments"),
    api("GET", "/modules/" + id + "/announcements"),
  ]);
  const page = el(
    "div",
    {},
    el("a", { class: "link", href: "#/modules", text: "All modules" }),
    title(module.code),
    el("p", { class: "muted", text: module.name })
  );
  page.append(announcementsSection(announcements));
  page.append(el("h2", { class: "page-title display", text: "Assessments" }));
  if (assessments.length === 0) page.append(empty("No assessments yet."));
  if (state.user.role === "student") {
    const marks = await Promise.all(
      assessments.map((a) => Promise.all([api("GET", "/assessments/" + a.id + "/grades"), api("GET", "/assessments/" + a.id + "/practice")]))
    );
    assessments.forEach((a, i) => page.append(studentAssessmentCard(a, marks[i][0], marks[i][1])));
    return page;
  }
  const students = await api("GET", "/modules/" + id + "/students");
  assessments.forEach((a) => page.append(lecturerAssessmentCard(a, students)));
  page.append(createAssessmentCard(id), announcementForm(id));
  page.append(el("h2", { class: "page-title display", text: "Students" }));
  if (students.length === 0) page.append(empty("No students have joined yet."));
  students.forEach((s) => page.append(card(el("h3", { text: s.full_name }), el("span", { class: "muted small", text: s.email }))));
  return page;
}

function answerView(result) {
  if (!result.supported) return card(el("p", { text: result.message }));
  const view = card(el("p", { class: "prewrap", text: result.answer }));
  result.citations.forEach((c) =>
    view.append(
      el(
        "div",
        { class: "cite" },
        el("strong", { class: "small", text: "[" + c.index + "] " + c.document_title + ", " + c.label }),
        el("p", { class: "muted small", text: c.snippet })
      )
    )
  );
  return view;
}

function textView(heading, text) {
  return card(el("h3", { text: heading }), el("p", { class: "prewrap", text }));
}

function quizView(questions) {
  const wrap = el("div", {});
  const score = el("p", { class: "muted", "aria-live": "polite", text: "Tap an answer to check it." });
  let answered = 0;
  let correct = 0;
  wrap.append(card(el("h3", { text: "Quiz" }), score));
  questions.forEach((q, qi) => {
    const options = [];
    const explanation = el("p", { class: "muted small prewrap" });
    const view = card(el("strong", { text: qi + 1 + ". " + q.question }));
    q.options.forEach((text, oi) => {
      const button = el("button", { class: "opt", type: "button", text });
      button.addEventListener("click", () => {
        options.forEach((b, i) => {
          b.disabled = true;
          if (i === q.answer_index) b.classList.add("right");
        });
        answered += 1;
        if (oi === q.answer_index) correct += 1;
        else button.classList.add("wrong");
        explanation.textContent = q.explanation;
        score.textContent = "Score: " + correct + " of " + answered + " answered, " + questions.length + " questions";
      });
      options.push(button);
      view.append(button);
    });
    view.append(explanation);
    wrap.append(view);
  });
  return wrap;
}

function flashView(cards) {
  const wrap = el("div", {}, card(el("h3", { text: "Flashcards" }), el("p", { class: "muted", text: "Tap a card to flip it." })));
  cards.forEach((c) => {
    let showingFront = true;
    const button = el("button", { class: "flash", type: "button", text: c.front });
    button.addEventListener("click", () => {
      showingFront = !showingFront;
      button.textContent = showingFront ? c.front : c.back;
    });
    wrap.append(button);
  });
  return wrap;
}

async function runTool(kind, doc, button, output) {
  await guarded(button, async () => {
    const body = kind === "quiz" || kind === "flashcards" ? { document_id: doc.id, count: kind === "quiz" ? 5 : 10 } : { document_id: doc.id };
    const result = await api("POST", "/study/" + kind, body);
    if (kind === "summary") output.replaceChildren(textView("Summary: " + doc.title, result.text));
    else if (kind === "revision-notes") output.replaceChildren(textView("Revision notes: " + doc.title, result.text));
    else if (kind === "quiz") output.replaceChildren(quizView(result.questions));
    else output.replaceChildren(flashView(result.cards));
    output.scrollIntoView({ block: "start" });
  });
}

function documentCard(doc, output) {
  const actions = el("div", { class: "chips", style: "margin-top:.7rem" });
  const tools = [
    ["summary", "Summary"],
    ["revision-notes", "Notes"],
    ["quiz", "Quiz"],
    ["flashcards", "Flashcards"],
  ];
  if (doc.status === "ready") {
    tools.forEach(([kind, label]) => {
      const button = el("button", { class: "btn small", type: "button", text: label });
      button.addEventListener("click", () => runTool(kind, doc, button, output));
      actions.append(button);
    });
  }
  const reindex = el("button", { class: "btn small", type: "button", text: "Re-index" });
  reindex.addEventListener("click", () =>
    guarded(reindex, async () => {
      await api("POST", "/documents/" + doc.id + "/reindex");
      toast("Re-indexed");
      route();
    })
  );
  const remove = el("button", { class: "btn small", type: "button", text: "Delete" });
  remove.addEventListener("click", () => {
    if (!confirm("Delete " + doc.title + "? This removes the file and its study data.")) return;
    guarded(remove, async () => {
      await api("DELETE", "/documents/" + doc.id);
      toast("Deleted");
      route();
    });
  });
  actions.append(reindex, remove);
  return card(
    el(
      "div",
      { class: "row" },
      el("h3", { text: doc.title }),
      el("span", { class: "chip " + (doc.status === "ready" ? "good" : doc.status === "failed" ? "risk" : ""), text: doc.status })
    ),
    el("span", { class: "muted small", text: doc.kind.toUpperCase() + ", " + doc.chunk_count + " passages indexed" }),
    doc.error && el("p", { class: "small", text: doc.error }),
    actions
  );
}

function uploadCard(modules) {
  const file = el("input", { id: "ufile", type: "file", accept: ".pdf,.docx,.txt", required: true });
  const name = el("input", { id: "utitle", maxlength: 160 });
  const linked = el(
    "select",
    { id: "umodule" },
    el("option", { value: "", text: "Not linked to a module" }),
    modules.map((m) => el("option", { value: String(m.id), text: m.code + " " + m.name }))
  );
  const submit = el("button", { class: "btn primary block", type: "submit", text: "Upload notes" });
  const form = el(
    "form",
    { class: "stack" },
    field("PDF, Word or text file (up to 5 MB)", file),
    field("Title (optional)", name),
    field("Module (optional)", linked),
    submit
  );
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    guarded(submit, async () => {
      if (!file.files[0]) throw new Error("Choose a file first");
      const body = new FormData();
      body.append("file", file.files[0]);
      if (name.value.trim()) body.append("title", name.value.trim());
      if (linked.value) body.append("module_id", linked.value);
      const doc = await api("POST", "/documents", body);
      toast(doc.status === "ready" ? "Notes are ready to study from" : doc.error || "Could not process this file", doc.status !== "ready");
      route();
    });
  });
  return card(el("h3", { text: "Add notes" }), form);
}

function askCard(docs, output) {
  const question = el("textarea", { id: "question", maxlength: 500, required: true, placeholder: "What is polymorphism in Java?" });
  const scope = el(
    "select",
    { id: "scope" },
    el("option", { value: "", text: "All my notes" }),
    docs.filter((d) => d.status === "ready").map((d) => el("option", { value: String(d.id), text: d.title }))
  );
  const ask = el("button", { class: "btn primary", type: "submit", text: "Ask my notes" });
  const explain = el("button", { class: "btn", type: "button", text: "Explain simply" });
  const run = (path, key) =>
    guarded(path === "ask" ? ask : explain, async () => {
      const text = question.value.trim();
      if (text.length < 2) throw new Error("Type a question first");
      const body = { [key]: text };
      if (scope.value) body.document_ids = [Number(scope.value)];
      output.replaceChildren(answerView(await api("POST", "/study/" + path, body)));
      output.scrollIntoView({ block: "start" });
    });
  const form = el(
    "form",
    { class: "stack" },
    field("Question or concept", question),
    field("Search in", scope),
    el("div", { class: "row" }, ask, explain)
  );
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    run("ask", "question");
  });
  explain.addEventListener("click", () => run("explain", "concept"));
  return card(el("h3", { text: "Ask your notes" }), form);
}

async function pageNotes() {
  const [docs, modules] = await Promise.all([api("GET", "/documents"), api("GET", "/modules")]);
  const output = el("div", { id: "output", "aria-live": "polite" });
  const page = el("div", {}, title("Study notes"), uploadCard(modules), askCard(docs, output), output);
  page.append(el("h2", { class: "page-title display", text: "Your notes" }));
  if (docs.length === 0) page.append(empty("Upload a PDF, Word or text file to start studying."));
  docs.forEach((d) => page.append(documentCard(d, output)));
  return page;
}

async function pageAlerts() {
  const notes = await api("GET", "/notifications");
  const page = el("div", {}, title("Alerts"));
  if (notes.length === 0) page.append(empty("You're all caught up."));
  notes.forEach((n) => {
    const read = el("button", { class: "btn small", type: "button", text: "Mark read" });
    read.addEventListener("click", () =>
      guarded(read, async () => {
        await api("POST", "/notifications/" + n.id + "/read");
        route();
      })
    );
    page.append(
      card(
        el("div", { class: "row" }, el("span", { class: "chip", text: n.kind }), !n.is_read && read),
        el("p", { class: n.is_read ? "muted" : "", text: n.message }),
        el("span", { class: "muted small", text: fmtDate(n.created_at) })
      )
    );
  });
  return page;
}

function start() {
  renderShell();
  history.replaceState(null, "", "#/home");
  route();
}

async function boot() {
  if (sessionStorage.getItem(REFRESH_KEY) && (await refreshSession())) {
    try {
      state.user = await api("GET", "/auth/me");
      renderShell();
      route();
      return;
    } catch (error) {
      state.user = null;
    }
  }
  renderAuth();
}

window.addEventListener("hashchange", route);
boot();
