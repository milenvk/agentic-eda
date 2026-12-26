"""The mock handset: one page of plain HTML and a few lines of JavaScript, served at `/feed`,
standing in for a customer's phone.

The page reads the stored texts of its phone every two seconds and writes them anew, each segment
of a text of the agency's in a bubble of its own under its sender. A text typed in the box is
posted to the webhook, as an SMS gateway posts it, under an id generated here. The webhook's reply
to a number of no customer is shown under the texts, as the phone would receive it, and a line of
the page's own says why there is no text to show: the number of the address is no customer's, or is
no number. The script sets every text as text, never as HTML, and chooses an element by the entry's
`kind`, never by a text.
"""

PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Travel Agency: Mock Handset</title>
<style>
  body { font-family: sans-serif; max-width: 22rem; margin: 2rem auto; }
  ol { list-style: none; padding: 0; }
  li { margin: 0.4rem 0; padding: 0.5rem 0.75rem; border-radius: 1rem; white-space: pre-wrap; overflow-wrap: anywhere; }
  li.customer { background: #bbf7d0; margin-left: 4rem; }
  li.agency { background: #f3f4f6; margin-right: 4rem; }
  li cite { display: block; font-size: 0.75rem; color: #6b7280; }
  form { display: flex; gap: 0.5rem; }
  input { flex: 1; padding: 0.5rem; }
</style>
</head>
<body>
<h1>Mock Handset</h1>
<p>The phone <b id="phone"></b>. To hold David's, open
<code>/feed?phone=%2B14155550102</code>.</p>
<p id="unread"></p>
<ol id="messages"></ol>
<p id="status"></p>
<form id="compose"><input id="text" autocomplete="off" required><button>Send</button></form>
<script>
const phone = new URLSearchParams(location.search).get("phone") || "+14155550101";
const list = document.getElementById("messages");
const notice = document.getElementById("status");
const unread = document.getElementById("unread");
document.getElementById("phone").textContent = phone;

// The line shown where the route refuses the phone of the address, by the status of its answer.
const REFUSED = {
  404: "No customer holds this phone number.",
  422: "This is not a phone number: write its + as %2B in the address.",
};

function bubble(entry, segment) {
  const item = document.createElement("li");
  item.className = entry.kind === "customer" ? "customer" : "agency";
  if (entry.sender) {
    const sender = document.createElement("cite");
    sender.textContent = entry.sender;
    item.appendChild(sender);
  }
  const words = document.createElement("span");
  words.textContent = segment;
  item.appendChild(words);
  return item;
}

async function load() {
  const response = await fetch(`/phones/${encodeURIComponent(phone)}/messages`);
  unread.textContent = REFUSED[response.status] ?? "";
  if (response.status in REFUSED) return;
  if (!response.ok) throw new Error(`the messages answered ${response.status}`);
  const { messages } = await response.json();
  list.replaceChildren(...messages.flatMap((entry) => entry.segments.map((each) => bubble(entry, each))));
}

function repeat() {
  load().catch((error) => console.warn(error.message)).then(() => setTimeout(repeat, 2000));
}

document.getElementById("compose").onsubmit = async (event) => {
  event.preventDefault();
  const input = document.getElementById("text");
  const id = `${Date.now()}-${Math.random().toString(36).slice(2)}`;
  const body = JSON.stringify({ message_id: id, from_phone: phone, text: input.value });
  const headers = { "content-type": "application/json" };
  const response = await fetch("/webhooks/sms", { method: "POST", headers, body }).catch(() => null);
  if (!response || !response.ok) {
    notice.textContent = "The text is not sent, and it stays in the box.";
    return;
  }
  notice.textContent = (await response.json()).reply ?? "";
  input.value = "";
};

repeat();
</script>
</body>
</html>
"""
