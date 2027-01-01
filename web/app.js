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
const date = (iso) => new Date(iso + "T00:00").toLocaleDateString("en-IN", { day: "numeric", month: "long" });

async function call(path, body) {
  const r = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: body && JSON.stringify(body) });
  const out = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(typeof out.detail === "string" ? out.detail : "The server did not answer. Please try again.");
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
    const m = r.text.match(/^(.+?) \d\d:\d\d, (₹[\d,.]*\d) by .+? to (.+?)\. Approved/);
    return el("tr", {}, el("td", { textContent: m[1] }), el("td", { textContent: m[3] }), el("td", { textContent: "− " + m[2] }));
  });
  if (c.refund) rows.push(el("tr", { className: "in" }, el("td", { textContent: "Now" }), el("td", { textContent: `Refund ${c.refund.ref}` }), el("td", { textContent: "+ " + c.refund.amount })));
  return el("table", { className: "book" }, el("caption", { textContent: `${c.customer}'s account` }), el("tbody", {}, ...rows));
}

function draw(c, note) {
  const d = c.decision, done = c.status !== "waiting for approval" && c.status !== "with a person";
  const left = el("div", { className: "left" },
    el("h3", { textContent: "The complaint" }), el("p", { className: "says" }, ...marked(c.complaint, c.proof_words)),
    el("h3", { textContent: "What the agent found" }),
    el("ul", { className: "rec" }, ...c.records.map((r) => el("li", { className: r.proof ? "proof" : "" },
      el("strong", {}, SOURCE[r.source], r.proof ? el("span", { className: "tagp", textContent: " (the proof)" }) : ""), r.text))),
    c.letter && el("h3", { textContent: "The letter it wrote" }), c.letter && el("p", { className: "letter", textContent: c.letter }));

  const title = d.action === "pay" ? ["sum", `Pay ${d.total}`] : d.action === "decline" ? ["sum words", "No refund"] : ["sum words", "The agent will not decide this one"];
  const why = [...d.lines.map((l) => (d.lines.length > 1 ? `${l.amount}: ` : "") + l.why), ...d.reasons.map((r) => r.why)];
  const right = el("div", { className: "right" }, passbook(c),
    el("p", { className: title[0], textContent: title[1] }),
    el("ul", { className: "why" }, c.cause && c.cause !== "unclear" && el("li", {}, el("strong", { textContent: CAUSE[c.cause] + "." })), ...why.map((w) => el("li", { textContent: w }))),
    d.deadlines.length > 0 && el("p", { className: "due", textContent: d.deadlines.map((x) => `${x.what} by ${date(x.by)}.`).join(" ") }));

  if (c.status === "waiting for approval") {
    const yes = el("button", { type: "button", textContent: d.action === "pay" ? "Approve and pay" : "Approve and send the letter" });
    const no = el("button", { type: "button", className: "no", textContent: "Send back" });
    yes.onclick = () => answer("approve", [yes, no]);
    no.onclick = () => answer("reject", [yes, no]);
    right.append(el("div", { className: "act" }, yes, no));
  } else if (!done) {
    right.append(el("p", { className: "after", textContent: "No refund is drafted, so there is nothing to approve. A person takes the case from here." }));
  } else {
    const paid = Boolean(c.refund), back = c.status.startsWith("sent back");
    const again = el("button", { type: "button", className: "link", textContent: "Start this case again" });
    again.onclick = () => { open(c.case_id); sheet.querySelector(".act button").focus(); };
    right.append(el("div", {}, el("p", { className: "stamp" + (back ? " back" : ""), textContent: back ? "Sent back" : "Approved", tabIndex: -1 })),
      el("p", { className: "after", textContent: back ? "Nothing was paid and no letter was sent." : paid ? `${c.refund.amount} is in the account. The letter is on its way.` : "The letter is on its way. No money moved." }), again);
  }
  if (note) right.append(el("p", { className: "err", role: "alert", textContent: note }));
  sheet.replaceChildren(left, right);
}

async function answer(decision, buttons) {
  const shown = current;
  buttons.forEach((b) => (b.disabled = true));
  try {
    opening ??= call(`/api/cases/${shown.case_id}/open`);
    const live = await opening;
    const out = await call(`/api/threads/${live.thread}/answer`, { case_id: shown.case_id, decision, fingerprint: shown.fingerprint });
    if (current !== shown) return;
    draw(out);
    sheet.querySelector(".stamp").focus({ preventScroll: true });
  } catch (e) {
    opening = null;
    if (current === shown) draw(shown, e.message);
  }
}

tabs.forEach((t) => t.addEventListener("click", () => open(t.dataset.id)));
open(tabs[0].dataset.id);
