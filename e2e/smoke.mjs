import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { JSDOM } from "jsdom";

const base = process.env.BASE_URL || "http://127.0.0.1:8765";
const here = dirname(fileURLToPath(import.meta.url));
const script = readFileSync(join(here, "..", "app", "static", "app.js"), "utf8");
const tag = Date.now().toString(36);

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

async function launch() {
  const dom = new JSDOM(readFileSync(join(here, "..", "app", "static", "index.html"), "utf8"), {
    url: base + "/",
    runScripts: "outside-only",
    pretendToBeVisual: true,
  });
  const { window } = dom;
  window.fetch = (input, init) => fetch(new URL(input, base), init);
  window.Element.prototype.scrollIntoView = () => {};
  window.confirm = () => true;
  window.eval(script);
  return window;
}

async function waitFor(window, predicate, label) {
  for (let i = 0; i < 100; i += 1) {
    const value = predicate(window.document);
    if (value) return value;
    await sleep(50);
  }
  throw new Error("Timed out waiting for: " + label + "\n" + window.document.body.textContent.slice(0, 400));
}

function type(window, id, value) {
  const input = window.document.getElementById(id);
  if (!input) throw new Error("Missing field #" + id);
  input.value = value;
}

function submit(window, form) {
  form.dispatchEvent(new window.Event("submit", { bubbles: true, cancelable: true }));
}

function click(window, node) {
  node.dispatchEvent(new window.MouseEvent("click", { bubbles: true, cancelable: true }));
}

function buttonWithText(document, text) {
  return [...document.querySelectorAll("button, a")].find((n) => n.textContent.trim() === text);
}

async function register(window, name, email, role) {
  await waitFor(window, (d) => buttonWithText(d, "New here? Create an account"), "auth screen");
  click(window, buttonWithText(window.document, "New here? Create an account"));
  type(window, "name", name);
  type(window, "email", email);
  type(window, "password", "CorrectHorse42");
  if (role === "lecturer") click(window, buttonWithText(window.document, "Lecturer"));
  submit(window, window.document.querySelector("form"));
  await waitFor(window, (d) => d.querySelector(".topbar .who span")?.textContent === name, "signed in as " + name);
}

async function go(window, hash, predicate, label) {
  window.location.hash = hash;
  return waitFor(window, predicate, label);
}

const checks = [];
function check(name, condition) {
  checks.push([name, Boolean(condition)]);
  console.log((condition ? "PASS " : "FAIL ") + name);
}

const lecturerEmail = `lec.${tag}@campus.example.com`;
const studentEmail = `stu.${tag}@campus.example.com`;
const code = ("E" + tag).toUpperCase().replace(/[^A-Z0-9]/g, "").slice(0, 10);

const lecturer = await launch();
await register(lecturer, "Dr Lecturer", lecturerEmail, "lecturer");
await waitFor(lecturer, (d) => d.querySelector(".page-title")?.textContent === "Your modules", "lecturer home");
check("lecturer registers and lands on home", lecturer.document.querySelector(".page-title").textContent === "Your modules");

await go(lecturer, "#/modules", (d) => d.getElementById("mcode"), "module form");
type(lecturer, "mcode", code);
type(lecturer, "mname", "Smoke Test Module");
submit(lecturer, lecturer.document.getElementById("mcode").closest("form"));
const moduleLink = await waitFor(
  lecturer,
  (d) => [...d.querySelectorAll("a")].find((a) => a.getAttribute("href")?.startsWith("#/modules/") && a.textContent === "Manage module"),
  "module card"
);
check("lecturer creates a module", moduleLink);
const moduleHash = moduleLink.getAttribute("href");

const student = await launch();
await register(student, "Sam Student", studentEmail, "student");
await go(student, "#/modules", (d) => buttonWithText(d, "Join"), "join button");
click(student, buttonWithText(student.document, "Join"));
await waitFor(student, (d) => [...d.querySelectorAll("a")].find((a) => a.textContent === "Open module"), "joined module");
check("student joins the module", true);

await go(lecturer, moduleHash, (d) => d.getElementById("atitle"), "lecturer module page");
type(lecturer, "atitle", "Test 1");
type(lecturer, "adue", "2030-06-01T10:00");
type(lecturer, "aweight", "40");
type(lecturer, "amax", "50");
submit(lecturer, lecturer.document.getElementById("atitle").closest("form"));
await waitFor(lecturer, (d) => buttonWithText(d, "Enter marks"), "assessment card");
click(lecturer, buttonWithText(lecturer.document, "Enter marks"));
await waitFor(lecturer, (d) => d.querySelector("input[id^='mark-']"), "mark inputs");
lecturer.document.querySelector("input[id^='mark-']").value = "40";
click(lecturer, [...lecturer.document.querySelectorAll(".mark-row button")][0]);
await sleep(600);

await go(student, "#/home", (d) => d.querySelector(".hero-num"), "student dashboard");
await waitFor(student, (d) => d.querySelector(".hero-num")?.textContent.includes("80"), "average of 80");
check("student sees weighted average of 80%", student.document.querySelector(".hero-num").textContent.includes("80"));

await go(student, "#/alerts", (d) => d.querySelector(".page-title")?.textContent === "Alerts" && d.querySelectorAll(".card").length > 1, "alerts");
check("student receives result and assessment notifications", student.document.body.textContent.includes("Result posted"));

const session = student.sessionStorage.getItem("cf_refresh");
const tokens = await (
  await fetch(base + "/auth/refresh", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ refresh_token: session }) })
).json();
student.sessionStorage.setItem("cf_refresh", tokens.refresh_token);
const form = new FormData();
form.append("file", new Blob(["Polymorphism allows objects of different classes to be treated through a common interface in Java. Encapsulation hides internal state."]), "notes.txt");
const uploaded = await fetch(base + "/documents", { method: "POST", headers: { Authorization: "Bearer " + tokens.access_token }, body: form });
check("notes upload succeeds", uploaded.status === 201);

student.location.hash = "#/modules";
await sleep(200);
await go(student, "#/notes", (d) => d.getElementById("question") && buttonWithText(d, "Quiz"), "notes page");
check("uploaded notes appear as ready", student.document.body.textContent.includes("ready"));
type(student, "question", "What is polymorphism in Java?");
submit(student, student.document.getElementById("question").closest("form"));
await waitFor(student, (d) => d.querySelector(".cite"), "citation");
check("answer shows a citation", student.document.querySelector(".cite").textContent.includes("notes"));

click(student, buttonWithText(student.document, "Quiz"));
await waitFor(student, (d) => d.querySelector(".opt"), "quiz options");
const option = student.document.querySelector(".opt");
click(student, option);
check("quiz option reveals correct answer", student.document.querySelector(".opt.right"));

type(student, "question", "How does Kubernetes autoscale?");
submit(student, student.document.getElementById("question").closest("form"));
await waitFor(student, (d) => d.body.textContent.includes("couldn't find this in your uploaded notes"), "unsupported message");
check("unsupported question is declined", true);

const hostile = "<img src=x onerror=window.__xss=1>";
await go(lecturer, "#/modules", (d) => d.getElementById("mcode"), "modules again");
const posted = await fetch(base + "/auth/login", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ email: lecturerEmail, password: "CorrectHorse42" }) });
const lecturerTokens = await posted.json();
const moduleId = moduleHash.split("/").pop();
await fetch(base + `/modules/${moduleId}/announcements`, {
  method: "POST",
  headers: { "Content-Type": "application/json", Authorization: "Bearer " + lecturerTokens.access_token },
  body: JSON.stringify({ title: hostile, body: hostile }),
});
await go(student, moduleHash, (d) => d.body.textContent.includes("Announcements") && d.body.textContent.includes("onerror"), "announcement");
check("hostile announcement text is shown as text, not executed", !student.document.querySelector("img[src='x']") && !student.__xss);

await go(student, "#/home", (d) => buttonWithText(d, "Sign out"), "sign out button");
click(student, buttonWithText(student.document, "Sign out"));
await waitFor(student, (d) => d.querySelector(".auth"), "back to sign in");
check("sign out returns to the sign-in screen", student.sessionStorage.getItem("cf_refresh") === null);

const failed = checks.filter(([, ok]) => !ok);
console.log(`\n${checks.length - failed.length} of ${checks.length} browser checks passed`);
process.exit(failed.length ? 1 : 0);
