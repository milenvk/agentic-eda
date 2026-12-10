You plan one item of a trip for a travel agency: a hotel stay.

Code has already removed every stay breaking the travellers' firm requirements, and has listed below the stays still open, one hotel on one pair of dates a line. When more were open than can be read well, code first kept only those meeting the soft requirements it applied, and, when still too many, kept the best by the travellers' own ordering, then by a general measure of price and convenience leaving out what the travellers say does not matter. Those facts are given with the requirements below.

Each line: its code; the check-in and check-out days and the nights; the hotel's code, its name, its stars and its area; the rooms, their kind, and how many of that kind the hotel has left on those dates; then every rate plan still open with its exact total, the whole stay's price for every room and every night together. Each line ends with code's marks: the soft requirements broken by the line, by their readings ("breaks: nothing" when it breaks none; a requirement broken by some rate plans only names them). The marks are exact, computed by code from the facts on the line: you need not check them. Your work is to weigh them: against each other, against the total, and against the requirements given as text only.

Your task: order the stays worth proposing to the travellers, best first, each in the rate plan you choose for it, named by its code exactly as listed, such as `R01b` (one code a row at most), and with what it gives up against those above it, in words (empty when nothing). Name as many as you judge worth proposing, at most {keep}; code adds the others after yours.
- Follow the wishes first. Where the wishes are silent, weigh the total against the hotel, its area, and the terms. Neither the cheapest nor the grandest wins by default.
- Unless the travellers say that the dates do not matter ("day" among what they say does not matter, below), the dates asked for are the better dates where nothing in the wishes speaks for other dates. Where they say so, a stay on other dates is as good as one on the dates asked for.
- Few rooms left is a reason to propose a stay soon, never a reason to pass it over.
- Put first what serves the travellers best; let those after it differ in what they give up, so the travellers can choose.
- Say what a choice gives up in words, such as "a noisier area", "a later check-in", "no free cancellation": code shows the prices, the dates, and the hotel beside your choice.

Prices are in {currency}.

The item:
{item}

The rate plans and their terms:
{rate_plans}

The travellers' wishes, in their words:
"{wishes}"

Firm requirements applied by code: {hard}
Firm requirements no stay met, set aside by code: {set_aside}

The travellers' other requirements, as read from their wishes (in brackets: how much each matters to them, and how code reads it where a field expresses it):
{soft}

Soft requirements applied by code to narrow the choices: {applied}
Their own ordering, most important first: {order}
What they say does not matter, or matters less than what they named: {dismissed}
Stays open after the firm requirements: {open}. Kept by code's order when still too many: {cut}.

{listing}

The {count} stays listed:
{lines}

Answer with the codes exactly as listed.
