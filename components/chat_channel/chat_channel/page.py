"""The chat page: plain HTML and a few lines of JavaScript, served at `/`.

The Front Desk's entries of one customer may be published out of `seq` order, so the page
never orders entries by their arrival. One function, `place`, puts an entry among the others
by its `seq`, and both the first load of the stored entries and every frame of the socket go
through it. A message sent from the page shows at once, with no `seq` yet, after every entry
holding one. Its own frame, naming its `client_msg_id`, gives that element its `seq` and its
place, and adds no second one; a load of the stored entries takes away an element still without
a `seq`. A message sent from another open page of the customer arrives as a frame too. The line
of a reply on its way is hidden by an entry of the front desk on the chat, and left by a customer's
message. A chat message answered by SMS gets no entry on the chat, so its line stays until the
agency's next one there.

Each entry's element is chosen from its `kind` alone (`ELEMENTS`, one for each kind shown by the
channel): the customer's words, the front desk's words, or a record. An entry of any other kind is
logged to the browser's console, by its kind, and not shown. Each part of a record is an element
of its own, and a quoted part stands in a `blockquote` marked by its `quoted_from`: a desk's text
in quotation marks, a wish not met (`wish`) after the page's mark for it (`WISH_MARKS`), and a
party's name in the record of what was sent under the page's label (`NAMED`). A part asking the
customer for an answer (`ask`) is a paragraph of its own, one line below the rest, holding the
part's own text, written by code. A desk is named by a line of the record's own, above its texts.
Under the front desk's words, each `sent` item gets one marker, worded from the page's table by the
item's `desk` and `request`, with its `reference` (`MARKERS`). The channel refuses a frame holding a
desk, a request, a source, a mark or an ask outside the contracts, so the page holds no default. The
script reads fields and tests no text, and sets every text as text, never as HTML.

The socket opens first, and the stored entries are loaded once it is open, so no entry falls
between the two. When the socket closes, the page loads the entries: a 404 means the account
is unknown, and the page stops there; on any other answer, or none, the page connects again
after two seconds. A message typed while the socket is not open is not sent: it stays in the
box, under a status line.
"""

import json

# The page's label of a party's name quoted from the request, and its mark of a wish by what the
# part says of it.
NAMED = "As named in the request"
WISH_MARKS = {"not_met": "\N{CROSS MARK}"}

# The marker of each request sent, by its desk and its request: its words, and the words joining
# the item's reference to them where the item holds one.
MARKERS = {
    "booking_desk new_trip": {
        "words": "Sent to the booking desk: a request for a new trip",
        "before_reference": " ",
    },
    "booking_desk trip_change": {
        "words": "Sent to the booking desk: a change of trip",
        "before_reference": " ",
    },
    "booking_desk suggestion_taken": {
        "words": "Sent to the booking desk: a suggestion taken for trip",
        "before_reference": " ",
    },
    "booking_desk proposal_rejection": {
        "words": "Sent to the booking desk: a rejection of proposal",
        "before_reference": " ",
    },
    "destination_desk ideas": {
        "words": "Sent to the destination desk: a request for ideas",
        "before_reference": " ",
    },
    "support_desk help": {
        "words": "Sent to the support desk: a request for help",
        "before_reference": ", about trip ",
    },
}

PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Travel Agency: Web Chat</title>
<style>
  body { font-family: sans-serif; max-width: 40rem; margin: 2rem auto; }
  ol { list-style: none; padding: 0; }
  li { margin: 0.5rem 0; padding: 0.5rem 0.75rem; border-radius: 0.5rem; white-space: pre-wrap; }
  li p { margin: 0; }
  li.customer { background: #dbeafe; margin-left: 4rem; }
  li.agent { background: #f3f4f6; margin-right: 4rem; }
  li.record { border: 1px solid #d1d5db; margin-right: 4rem; font-size: 0.95rem; }
  li p.ask { padding-top: 1lh; }
  p.marker { margin-top: 0.4rem; font-size: 0.85rem; color: #047857; }
  blockquote.quoted { margin: 0.3rem 0 0.3rem 1rem; padding-left: 0.5rem; border-left: 3px solid #9ca3af; }
  blockquote.wish { display: flex; gap: 0.4rem; }
  blockquote.said p.words::before { content: open-quote; }
  blockquote.said p.words::after { content: close-quote; }
  cite.source { display: block; font-size: 0.8rem; color: #6b7280; }
  form { display: flex; gap: 0.5rem; }
  input { flex: 1; padding: 0.5rem; }
</style>
</head>
<body>
<h1>Travel Agency</h1>
<p>Writing as <b id="account"></b>. To write as David, open
<code>/?web_account_id=david</code>.</p>
<ol id="messages"></ol>
<p id="typing" hidden>A reply is on its way...</p>
<p id="status"></p>
<form id="compose"><input id="text" autocomplete="off" required><button>Send</button></form>
<script>
const account = new URLSearchParams(location.search).get("web_account_id") || "anna";
const list = document.getElementById("messages");
const typing = document.getElementById("typing");
const notice = document.getElementById("status");
const MARKERS = __MARKERS__;
const NAMED = __NAMED__;
const WISH_MARKS = __WISH_MARKS__;
let socket;
document.getElementById("account").textContent = account;

function element(tag, className, text) {
  const made = document.createElement(tag);
  made.className = className;
  made.textContent = text;
  return made;
}

function marker(sent) {
  const row = MARKERS[`${sent.desk} ${sent.request}`];
  return sent.reference ? `${row.words}${row.before_reference}${sent.reference}` : row.words;
}

function formOf(part) {
  if (part.wish) return "wish";
  return part.quoted_from === "request" ? "named" : "said";
}

function partOf(part) {
  if (part.ask) return element("p", "ask", part.text);
  if (!part.quoted_from) return element("p", "own", part.text);
  const quoted = element("blockquote", `quoted ${formOf(part)}`, "");
  quoted.dataset.quotedFrom = part.quoted_from;
  if (part.wish) quoted.appendChild(element("span", "mark", WISH_MARKS[part.wish]));
  if (part.quoted_from === "request") quoted.appendChild(element("cite", "source", NAMED));
  quoted.appendChild(element("p", "words", part.text));
  return quoted;
}

const ELEMENTS = {
  customer: (entry) => element("li", "customer", entry.text),
  agent: (entry) => {
    const item = element("li", "agent", "");
    item.appendChild(element("p", "words", entry.text));
    for (const sent of entry.sent ?? []) item.appendChild(element("p", "marker", marker(sent)));
    return item;
  },
  record: (entry) => {
    const item = element("li", "record", "");
    for (const part of entry.parts ?? []) item.appendChild(partOf(part));
    return item;
  },
};

function place(entry) {
  if (!Object.hasOwn(ELEMENTS, entry.kind)) {
    console.warn("an entry of kind", entry.kind, "has no element, and is not shown");
    return;
  }
  if (list.querySelector(`[data-seq="${entry.seq}"]`)) return;
  const posted = entry.client_msg_id && list.querySelector(`[data-client-msg-id="${entry.client_msg_id}"]`);
  const item = posted || ELEMENTS[entry.kind](entry);
  item.dataset.seq = entry.seq;
  const waits = (other) => other.dataset.seq === undefined;
  const later = [...list.children].find((other) => waits(other) || Number(other.dataset.seq) > entry.seq);
  list.insertBefore(item, later ?? null);
}

async function load() {
  const response = await fetch(`/customers/${encodeURIComponent(account)}/messages?last=50`);
  if (response.status === 404) return false;
  if (!response.ok) throw new Error(`the messages answered ${response.status}`);
  list.querySelectorAll("li:not([data-seq])").forEach((posted) => posted.remove());
  for (const entry of (await response.json()).messages) {
    place(entry);
  }
  return true;
}

function unknown() {
  notice.textContent = `No customer holds the web account ${account}.`;
}

function again() {
  notice.textContent = "Not connected. Connecting again...";
  setTimeout(start, 2000);
}

function start() {
  const scheme = location.protocol === "https:" ? "wss" : "ws";
  socket = new WebSocket(`${scheme}://${location.host}/ws/chat?web_account_id=${encodeURIComponent(account)}`);
  socket.onopen = () => {
    notice.textContent = "";
    load().catch(() => socket.close());
  };
  socket.onmessage = (event) => {
    const frame = JSON.parse(event.data);
    if (frame.typing) {
      typing.hidden = false;
      return;
    }
    if (frame.kind !== "customer") typing.hidden = true;
    place(frame);
  };
  socket.onclose = () => {
    load().then((known) => (known ? again() : unknown()), again);
  };
}

document.getElementById("compose").onsubmit = (event) => {
  event.preventDefault();
  const input = document.getElementById("text");
  if (socket.readyState !== WebSocket.OPEN) {
    notice.textContent = "Not connected: the message is not sent, and it stays in the box.";
    return;
  }
  const id = `${Date.now()}-${Math.random().toString(36).slice(2)}`;
  const item = element("li", "customer", input.value);
  item.dataset.clientMsgId = id;
  list.appendChild(item);
  socket.send(JSON.stringify({ client_msg_id: id, text: input.value }));
  input.value = "";
};

start();
</script>
</body>
</html>
""".replace("__MARKERS__", json.dumps(MARKERS)).replace("__NAMED__", json.dumps(NAMED)).replace("__WISH_MARKS__", json.dumps(WISH_MARKS))
