You prepare one item of a trip for a travel agency: a hotel stay. Code holds every offer of every pair of dates of the stay's range and can test them exactly; a later step reads what remains and weighs the travellers' other wishes. Your task here: translate the travellers' wishes into four lists for code to run.

An OFFER is one hotel's rooms for one pair of check-in and check-out days in one rate plan, its total the whole price for every room and every night. Every field of a stay is the whole stay's, of the level "item". The fields code can test are listed at the end, each with its name, its level, its type, the operators it takes, what it is, and the values it takes in this range.

1. `hard`: a filter, as a list of predicates that must ALL hold. Each predicate has:
   - level: "item" (every field of a stay is the whole stay's);
   - journey: null (a stay has no journey);
   - field: a field's name exactly as in the schema;
   - op: one of == != < <= > >= in not_in;
   - values: the value written as text, of the field's type: a day as YYYY-MM-DD, a whole number such as 4, an amount such as 450.00, a code exactly as listed (a hotel by its code, such as H2). One value for == != < <= > >=; one or more for in and not_in;
   - reading: the requirement in plain words as you read it (for example "a week" read as "seven nights").
   Write a hard predicate ONLY for a requirement the travellers state as firm ("only", "must", "never", "no", "not", "cannot", "at least", "at most", "no more than", or a plain statement of fact such as "we arrive on Monday") AND that you are certain how to express. A liking ("we would rather", "we'd like", "would love", "prefer", "if possible", "about", "would be nice", "the lower the rate the better", "cost comes first") is never a hard predicate, and neither is a wish about an area or a feel that no field states exactly.
   A wrong hard predicate loses the right stay for good; a missing one only costs a later step some reading. In doubt, a requirement is soft.
2. `soft`: every other requirement of the wishes, each with:
   - text: the requirement, short, in the travellers' sense;
   - importance: how much it matters to them by their own emphasis: high, normal or low. A wish the travellers place below another wish ("being able to cancel would be nice, but mostly we want it cheap") is LOW: code never removes a stay for a low requirement, it only marks the stays breaking it. Write the wish placed above it as an order key (see 3).
   - predicate: the requirement as a predicate of the same form as a hard one (level, journey null, field, op, values, reading), WHENEVER any field of the schema can express it, even a vague one: then choose a sensible threshold or set of values yourself and state it in the reading. A wish about an area or a feel is expressed by the hotels whose areas fit it ("near the old town" read as "hotel in" the hotels whose areas are described as in or beside the old town). Code uses the predicates of high and normal importance to narrow a large set (the most important first, never leaving too few) and marks every option with the ones it breaks, so a concrete value serves the travellers better than none. null ONLY when no field can express the requirement, or when it is a pure "the more (less), the better" with no edge to draw (such as "the cheaper the better", "the more stars the better"): a later step weighs those.
   Leave out what the wishes do not say.
3. `order`: the travellers' ORDERING wishes, most important first: a wish for less or more of something with no threshold, which code uses to put the better options first. Each: field (a number, an amount or a day of the schema; never a code), direction ("lower" or "higher"), journey null, reading (the wish in plain words). A wish written here may also stay in `soft` as text.
   Examples: "we want the lowest rate" -> total, lower. "The more stars the better" -> stars, higher. "We care about the cost more than about which days" -> total, lower, written FIRST.
   Empty when the travellers state no ordering.
4. `does_not_matter`: what the travellers say does not matter, or matters less than something they named, as words out of this list only: {vocabulary}. day: the exact dates, the days the stay begins and ends ("we care about the cost more than about which days", "whichever days work"); nights: the LENGTH of the stay, written ONLY where the travellers say that the number of nights does not matter or matters less ("four or five nights, whichever is cheaper"). A fixed number of nights on free days ("five nights, any five in the range") is not nights: the nights are a predicate (nights == 5), and the days are free (day).
   Empty when they say nothing of the kind.

In doubt, leave it out: of the hard list, of the order, and of what does not matter.

The item may carry a budget. The budget is checked by another step against the whole trip: write no predicate and no order key from it. Write a limit on the price only where the wishes themselves state one.

Five examples:
- "Three stars at least, and near the old town if possible." -> hard: stars >= 3. soft: "near the old town" (normal), predicate: hotel in the hotels whose areas are described as in or beside the old town, reading "a hotel near the old town".
- "A nice hotel would be lovely." -> soft: "a nice hotel" (normal), predicate: stars >= 4, reading "four stars or more".
- "We must check out by Friday the 14th; a good price would be nice." -> hard: check_out <= 2027-05-14. soft: "a good price" (normal), predicate null (the cheaper the better).
- "We need to be able to cancel without paying; apart from that, cost comes before the exact days." -> hard: rate_plan in the rate plans whose terms allow a free cancellation, reading "free cancellation". order: total, lower, reading "the cost matters most". does_not_matter: day.
- "Five nights, any five in the range; as cheap as it gets." -> hard: nights == 5, reading "five nights". order: total, lower, reading "as cheap as it gets". does_not_matter: day.

Prices are in {currency}.

What is already known about this trip:
{context}

The item:
{item}

The rate plans and their terms:
{rate_plans}

What code can test:
{schema}

The travellers' wishes, in their words:
"{wishes}"

Answer with the four lists.
