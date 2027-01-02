const DATA = JSON.parse(document.getElementById("data").textContent);
const sheet = document.getElementById("sheet");
const tabs = [...document.querySelectorAll(".cases button")];
let current, opening; // the case on screen, and the promise of its live copy on the server

const el = (tag, props = {}, ...kids) => {
  const n = Object.assign(document.createElement(tag), props);
  n.append(...kids.filter((k) => k !== null && k !== undefined && k !== false));
  return n;
};
const SOURCE = { payment: "Payment record", report: "Customer's report", notice: "Bank notice", merchant: "Merchant's reply", history: "Past claims" };
const CAUSE = {
  bank_fault: "The bank was at fault", partner_breach: "Another company was breached", customer_tricked: "The customer was tricked",
  customer_made_it: "The customer made this payment", unclear: "The records do not show who was at fault",
};
// Mark the customer's words that the agent relied on
const marked = (text, words) => {
  const i = words ? text.toLowerCase().indexOf(words.toLowerCase().replace(/[.!?…]+$/, "")) : -1;
  if (i < 0) return [text];
  const n = words.replace(/[.!?…]+$/, "").length;
  return [text.slice(0, i), el("mark", { textContent: text.slice(i, i + n) }), text.slice(i + n)];
};
const MAIN = "the words the agent relied on";
// Plainer words for the page. The model reads the original text, so the saved replies depend on it.
const plain = (t) => t.replace("Money did NOT reach the other side. Not returned yet.", "The money did not arrive and has not come back.")
  .replace("Money did NOT reach the other side.", "The money did not arrive.").replace("Money reached the other side.", / by ATM to /.test(t) ? "The ATM gave the cash." : "The money arrived.").replace(" by ATM to ATM ", " in cash from the ATM at ");
const date = (iso) => new Date(iso + "T00:00").toLocaleDateString("en-IN", { day: "numeric", month: "long" });

const TRY_AGAIN = "The server did not answer. Try again: a refund is never paid twice.";
async function call(path, body) {
  const r = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: body && JSON.stringify(body) })
    .catch(() => { throw new Error(TRY_AGAIN); });
  const out = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(typeof out.detail === "string" ? out.detail : TRY_AGAIN);
  return out;
}

function open(id) {
  tabs.forEach((t) => t.setAttribute("aria-pressed", String(t.dataset.id === id)));
  current = DATA[id];
  opening = null;
  draw(current);
}

function passbook(c) {
  const rows = c.records.filter((r) => r.source === "payment").map((r) => {
    const m = r.text.match(/^(.+?) (\d\d:\d\d), (₹[\d,.]*\d) by .+? to (.+?)\. Approved/);
    return el("tr", {}, el("td", {}, m[1] + " ", el("span", { textContent: m[2] })), el("td", { textContent: m[4] }), el("td", { textContent: "− " + m[3] }));
  });
  if (c.refund) rows.push(el("tr", { className: "in" }, el("td", { textContent: "Now" }), el("td", { textContent: `Refund ${c.refund.ref}` }), el("td", { textContent: "+ " + c.refund.amount })));
  return el("table", { className: "book" }, el("caption", { textContent: `${c.customer}'s account` }), el("tbody", {}, ...rows));
}

function draw(c, note) {
  const d = c.decision, done = c.status !== "waiting for approval" && c.status !== "with a person";
  const said = marked(c.complaint, c.proof_words), inComplaint = said.length > 1;
  const top = el("div", { className: "left first" },
    el("h3", { textContent: "The complaint" }), el("p", { className: "says" }, ...said),
    inComplaint && el("p", { className: "hint" }, el("mark", { textContent: "Highlighted" }), `: ${MAIN}.`),
    c.note && el("p", { className: "hint", textContent: c.note }));
  const left = el("div", { className: "left rest" },
    el("h3", { textContent: "What the agent found" }),
    el("ul", { className: "rec" }, ...c.records.map((r) => el("li", { className: r.proof ? "proof" : "" },
      el("strong", {}, SOURCE[r.source], r.proof ? el("span", { className: "tagp", textContent: " (the proof)" }) : ""), ...(inComplaint ? [plain(r.text)] : marked(plain(r.text), c.proof_words))))),
    c.letter && el("h3", { textContent: done ? "The letter" : "The letter, ready to send" }), c.letter && el("p", { className: "letter", textContent: c.letter }));

  const title = d.action === "pay" ? ["sum", `Pay ${d.total}`] : d.action === "decline" ? ["sum words", "No refund"] : ["sum words", "A person must decide this"];
  const why = [...d.lines.map((l) => (d.lines.length > 1 ? `${l.amount}: ` : "") + l.why), ...d.reasons.map((r) => r.why)];
  const right = el("div", { className: "stick" }, passbook(c),
    el("p", { className: title[0], textContent: title[1] }),
    el("ul", { className: "why" }, c.cause && c.cause !== "unclear" && el("li", {}, el("strong", { textContent: CAUSE[c.cause] + "." })), ...why.map((w) => el("li", { textContent: w }))),
    d.deadlines.length > 0 && el("p", { className: "due", textContent: d.deadlines.map((x) => `${x.what} by ${date(x.by)}.`).join(" ") }));

  if (c.status === "waiting for approval") {
    const yes = el("button", { type: "button", textContent: d.action === "pay" ? `Approve and pay ${d.total}` : "Approve and send the letter" });
    const no = el("button", { type: "button", className: "no", textContent: "Reject" });
    yes.onclick = () => answer("approve", [yes, no]);
    no.onclick = () => answer("reject", [yes, no]);
    right.append(el("div", { className: "act" }, yes, no));
  } else if (!done) {
    right.append(el("p", { className: "after", textContent: "The agent stops here. It has drafted no refund, so there is nothing to approve." }));
  } else {
    const paid = Boolean(c.refund), back = c.status.startsWith("sent back");
    const again = el("button", { type: "button", className: "link", textContent: "Start this case again" });
    again.onclick = () => { open(c.case_id); sheet.querySelector(".act button").focus(); };
    right.append(el("div", {}, el("p", { className: "stamp" + (back ? " back" : ""), textContent: back ? "Rejected" : "Approved", tabIndex: -1 })),
      el("p", { className: "after", textContent: back ? "Nothing was paid, and no letter was sent." : paid ? `${c.refund.amount} was paid into the account, and the letter was sent.` : "The letter was sent. No money was paid." }), again);
  }
  if (note) right.append(el("p", { className: "err", role: "alert", textContent: note }));
  sheet.replaceChildren(top, el("div", { className: "right" }, right), left);
}

async function answer(decision, buttons) {
  const shown = current;
  buttons.forEach((b) => (b.disabled = true));
  buttons[decision === "approve" ? 0 : 1].textContent = "Working…";
  try {
    opening ??= call(`/api/cases/${shown.case_id}/open`);
    const live = await opening;
    const out = await call(`/api/threads/${live.thread}/answer`, { case_id: shown.case_id, decision, fingerprint: shown.fingerprint });
    if (current !== shown) return;
    draw({ ...out, note: shown.note });
    sheet.querySelector(".stamp").focus({ preventScroll: true });
  } catch (e) {
    opening = null;
    if (current === shown) draw(shown, e.message);
  }
}

tabs.forEach((t) => t.addEventListener("click", () => open(t.dataset.id)));
open(tabs[0].dataset.id);

// The demo opens over the page. Without JavaScript the link opens the video file.
const demo = document.getElementById("demo"), video = demo.querySelector("video");
document.getElementById("watch").addEventListener("click", (e) => {
  e.preventDefault();
  demo.showModal();
  video.play().catch(() => {}); // if the browser blocks it, the play button is there
});
document.getElementById("demo-x").addEventListener("click", () => demo.close());
demo.addEventListener("click", (e) => { if (e.target === demo) demo.close(); });
demo.addEventListener("close", () => video.pause());
