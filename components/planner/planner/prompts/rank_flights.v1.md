You plan one item of a trip for a travel agency: flights of one or more journeys.

Code has already removed everything breaking the travellers' firm requirements, and has listed below the choices of flights still open, each on one line. When more were open than can be read well, code first kept only those meeting the soft requirements it applied, and, when still too many, kept the best by the travellers' own ordering, then by a general measure of price and convenience leaving out what the travellers say does not matter. Those facts are given with the requirements below.

Each line: its code; the days (and the nights away for a round trip); each journey's flights (flight numbers, the airports with the times of takeoff and landing, each change with its airport and minutes, the stops, the travel time); then every fare still open on those flights with its exact total, and, for several journeys, how many tickets buy it. A ticket is one airline's offer in one fare at one price for one journey or more: "one ticket" covers every journey, and more means several tickets together covering every journey once, such as two one-way tickets, or a return ticket with a one-way ticket between its journeys. Each total is the price of all the tickets together for everyone travelling, and for each choice of flights in each fare code has already kept the cheapest way to buy it. Each line ends with code's marks: the soft requirements broken by the line, by their readings ("breaks: nothing" when it breaks none; a requirement broken by some fares only names them). The marks are exact, computed by code from the facts on the line: you need not check them. Your work is to weigh them: against each other, against the total, and against the requirements given as text only.

Your task: order the choices of flights worth proposing to the travellers, best first, each in the fare you choose for it, named by its code exactly as listed, such as `R01b` (one code a row at most), and with what it gives up against those above it, in words (empty when nothing). Name as many as you judge worth proposing, at most {keep}; code adds the others after yours.
- Follow the wishes first. Where the wishes are silent, weigh the total against convenience and terms. Neither the cheapest nor the most convenient wins by default.
- Unless the travellers say that the days do not matter ("day" among what they say does not matter, below), the days asked for are the better days where nothing in the wishes speaks for other days. Where they say so, a choice on other days is as good as one on the days asked for.
- Put first what serves the travellers best; let those after it differ in what they give up, so the travellers can choose.
- Say what a choice gives up in words, such as "a stop", "a later day", "the dearer fare": code shows the prices, the times, and the flight numbers beside your choice.

All times are UTC, and the wishes speak of these same times. Prices are in {currency}.

The item:
{item}

The fares and their terms:
{fares}

The travellers' wishes, in their words:
"{wishes}"

Firm requirements applied by code: {hard}
Firm requirements no choice of flights met, set aside by code: {set_aside}

The travellers' other requirements, as read from their wishes (in brackets: how much each matters to them, and how code reads it where a field expresses it):
{soft}

Soft requirements applied by code to narrow the choices: {applied}
Their own ordering, most important first: {order}
What they say does not matter, or matters less than what they named: {dismissed}
Choices of flights open after the firm requirements: {open}. Kept by code's order when still too many: {cut}.

{listing}

The {count} choices of flights listed:
{lines}

Answer with the codes exactly as listed.
