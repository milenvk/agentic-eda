"""The chat page: plain HTML and a few lines of JavaScript, served at `/`.

The Front Desk's messages of one customer may be published out of `seq` order, so the page
never orders messages by their arrival. One function, `place`, puts a message among the others
by its `seq`, and both the first load of the stored messages and every frame of the socket go
through it. A message sent from the page shows at once, with no `seq` yet, after every message
shown so far, until the stored messages are loaded again.

The socket opens first, and the stored messages are loaded once it is open, so no reply falls
between the two. When the socket closes, the page loads the messages: a 404 means the account
is unknown, and the page stops there; on any other answer, or none, the page connects again
after two seconds. A message typed while the socket is not open is not sent: it stays in the
box, under a status line.
"""

PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Travel Agency: Web Chat</title>
<style>
  body { font-family: sans-serif; max-width: 40rem; margin: 2rem auto; }
  ol { list-style: none; padding: 0; }
  li { margin: 0.5rem 0; padding: 0.5rem 0.75rem; border-radius: 0.5rem; white-space: pre-wrap; }
  li.inbound { background: #dbeafe; margin-left: 4rem; }
  li.outbound { background: #f3f4f6; margin-right: 4rem; }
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
let socket;
document.getElementById("account").textContent = account;

function place(seq, direction, text) {
  if (list.querySelector(`[data-seq="${seq}"]`)) return;
  const item = document.createElement("li");
  item.dataset.seq = seq;
  item.className = direction;
  item.textContent = text;
  const later = [...list.querySelectorAll("[data-seq]")].find((other) => Number(other.dataset.seq) > seq);
  list.insertBefore(item, later ?? null);
}

async function load() {
  const response = await fetch(`/customers/${encodeURIComponent(account)}/messages?last=50`);
  if (response.status === 404) return false;
  if (!response.ok) throw new Error(`the messages answered ${response.status}`);
  list.querySelectorAll("li:not([data-seq])").forEach((sent) => sent.remove());
  for (const message of (await response.json()).messages) {
    place(message.seq, message.direction, message.content);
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
    typing.hidden = true;
    place(frame.seq, "outbound", frame.text);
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
  const sent = document.createElement("li");
  sent.className = "inbound";
  sent.textContent = input.value;
  list.appendChild(sent);
  socket.send(JSON.stringify({ client_msg_id: `${Date.now()}-${Math.random().toString(36).slice(2)}`, text: input.value }));
  input.value = "";
};

start();
</script>
</body>
</html>
"""
