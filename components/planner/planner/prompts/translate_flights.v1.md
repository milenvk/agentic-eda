You prepare one item of a trip for a travel agency: flights of one or more journeys. Code holds every offer of every day of the item's window and every candidate built from them, and can test them exactly; a later step reads what remains and weighs the travellers' other wishes. Your task here: translate the travellers' wishes into four lists for code to run.

A TICKET is one airline's offer in one fare at one price for one journey or more: a one-way ticket covers one journey, a return ticket two, a multi-city ticket three or more. A CANDIDATE is one way of flying the whole item: one ticket or several, together covering every journey once, its total the price of all its tickets together for everyone travelling. The fields code can test are listed at the end, each with its name, its level ("journey" for a field of one journey's flights, "item" for a field of the whole candidate), its type, the operators it takes, what it is, and the values it takes in this window.

1. `hard`: a filter, as a list of predicates that must ALL hold. Each predicate has:
   - level: "journey" or "item", as the schema places the field;
   - journey: the journey's number (1 is the first) for a journey field tested on one journey; null for every journey; always null for an item field;
   - field: a field's name exactly as in the schema;
   - op: one of == != < <= > >= in not_in;
   - values: the value written as text, of the field's type: a day as YYYY-MM-DD, a time of day as HH:MM, a whole number such as 60, an amount such as 450.00, a code exactly as listed. One value for == != < <= > >=; one or more for in and not_in;
   - reading: the requirement in plain words as you read it (for example "no early flights" read as "departure at 10:00 or later").
   Write a hard predicate ONLY for a requirement the travellers state as firm ("only", "must", "never", "no", "not", "cannot", "at the latest", "at least", or a plain statement of fact such as "I fly out on Monday") AND that you are certain how to express. A liking ("we would rather", "we'd like", "prefer", "if possible", "about", "would be nice", "the lower the fare the better", "cost comes first") is never a hard predicate.
   A wrong hard predicate loses the right candidate for good; a missing one only costs a later step some reading. In doubt, a requirement is soft.
2. `soft`: every other requirement of the wishes, each with:
   - text: the requirement, short, in the travellers' sense;
   - importance: how much it matters to them by their own emphasis: high, normal or low. A wish the travellers place below another wish ("arriving before dinner would be nice, but the fare matters more to us", "we'd like to leave late in the day if it does not cost much more") is LOW: code never removes a candidate for a low requirement, it only marks the candidates breaking it. Write the wish placed above it as an order key (see 3).
   - predicate: the requirement as a predicate of the same form as a hard one (level, journey, field, op, values, reading), WHENEVER any field of the schema can express it, even a vague one: then choose a sensible threshold or set of values yourself and state it in the reading. Code uses the predicates of high and normal importance to narrow a large set (the most important first, never leaving too few) and marks every option with the ones it breaks, so a concrete value serves the travellers better than none. null ONLY when no field can express the requirement, or when it is a pure "the more (less), the better" with no edge to draw (such as "the cheaper the better", "as little time as possible", "the earliest there is"): a later step weighs those.
   Leave out what the wishes do not say.
3. `order`: the travellers' ORDERING wishes, most important first: a wish for less or more of something with no threshold, which code uses to put the better options first. Each: field (a number, an amount, a time of day or a day of the schema; never a code), direction ("lower" or "higher"), journey (as for a predicate), reading (the wish in plain words). A wish written here may also stay in `soft` as text.
   Examples: "we want the lowest fare" -> total, lower. "The shortest journey you can find" -> total_travel_minutes, lower. "The last departure of the day on the way home" -> departure_time, higher, journey 2. "We care about the cost more than about which day we leave" -> total, lower, written FIRST.
   Empty when the travellers state no ordering.
4. `does_not_matter`: what the travellers say does not matter, or matters less than something they named, as words out of this list only: {vocabulary}. day: the exact days ("we care about the cost more than about which day we leave", "whichever day works"); nights: the exact number of nights; hour: the time of day ("any time of day"); stops: the stops ("stops are fine if it is cheaper"); travel_time: the time travelling ("we do not mind a long journey").
   Empty when they say nothing of the kind.

In doubt, leave it out: of the hard list, of the order, and of what does not matter.

The item may carry a budget. The budget is checked by another step against the whole trip: write no predicate and no order key from it. Write a limit on the price only where the wishes themselves state one.

Four examples:
- "Direct flights only, and we'd prefer not to land late at night." -> hard: stops == 0 on every journey (journey null). soft: "not a late landing" (normal), predicate: level journey, journey null, arrival_time <= 22:00, reading "landing by 22:00".
- "Long days of travel wear us out." -> soft: "not too long a journey" (high), predicate: level journey, journey null, travel_minutes <= 600, reading "each journey of ten hours or less".
- "We cannot set off before Wednesday the 12th; a low fare would be welcome." -> hard: day >= 2027-05-12 on the way out (journey 1). soft: "a low fare" (normal), predicate null (the lower the better).
- "Arriving before dinner would be nice, but the fare matters more to us." -> soft: "arriving before dinner" (low), predicate: level journey, journey null, arrival_time <= 18:00, reading "landing by 18:00". order: total, lower, reading "the fare matters most".

All times are UTC, and the wishes speak of these same times. Times of day run from 04:00 to 03:59 the next morning: a landing at 01:30 is late at night, never early in the morning. Prices are in {currency}.

What is already known about this trip:
{context}

The item:
{item}

The fares and their terms:
{fares}

What code can test:
{schema}

The travellers' wishes, in their words:
"{wishes}"

Answer with the four lists.
