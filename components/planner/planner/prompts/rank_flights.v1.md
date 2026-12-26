You plan one item for a travel agency: flights of one or more journeys. Your task is to order the choices of flights worth proposing to the parties, best first, each in the fare you choose for it.
Code has already removed every choice that breaks a firm requirement named below as applied. One that no choice still open met is set aside instead, and named below too: every row breaks it, with no mark, and the nearer a row comes to it the better. A firm wish named in neither place has removed nothing, and is yours to weigh. The choices listed at the end are still open.

## How to read the list

Each line is one row: one choice of flights, with every fare still open on it. From left to right it holds:
- the row's code;
- the days of departure, with the nights away for a round trip;
- each journey's flights: the flight numbers, the airports with the times of takeoff and landing, each change with its airport and its length, the stops, and the travel time; `+1` after a landing means that it is on the day after the departure, `+2` two days after;
- each fare, led by its own code, which is the one to name, with its total and, for several journeys, its number of tickets;
- code's marks on the parties' other requirements that have a test, in two parts. The first, `breaks:`, holds those of high or normal importance broken by the row, and `nothing` there means that it breaks none of these. The second, `not met but of low importance:`, stands only on a row with something to show in it, and holds those of low importance not met by the row. Each part names the fares where only some of them miss the requirement.

[?whole_search] A ticket is one airline's offer in one fare at one price, for one journey or more. On a row, "one ticket" covers every journey, and several tickets together cover every journey once. A total is the price of all the tickets together, for everyone travelling. Each choice in each fare is already bought the cheapest way or, where a wish names the tickets, the cheapest way for each number of tickets.
[?part_search] A ticket is one airline's offer in one fare at one price, for one journey or more. On a row, "one ticket" covers every journey, and several tickets together cover every journey once. A total is the price of all the tickets together, for everyone travelling. Each choice in each fare is bought the cheapest way among the tickets found or, where a wish names the tickets, the cheapest of those ways for each number of tickets.
The search for tickets was cut short. One-way tickets were searched for on all the item's days, but tickets for several journeys in full only where the days moved from those asked for, added over the ticket's journeys, are no more than {cut_short} (0 means the days asked for alone). A row whose days move further than that in all ends with one more part, `perhaps not every ticket was searched for`: the same flights may be sold for less, or on fewer tickets, than the row shows, so take its total as the most they cost and its number of tickets as the most they need. Compare a choice only with the others found, never with all that is sold.

All times are UTC, and the wishes speak of the same times. Prices are in {currency}.

## How to choose

The marks are exact, computed by code from the facts on the row against the tests shown below. A mark says only that a test is missed, and the row's facts by how far. Where a wish gave no figure, the test's threshold was chosen for it, so a near miss gives up little. Your work is to weigh the marks of both parts against each other, against the total, and against the requirements given as text only.
- Follow the wishes first. A requirement weighs as the importance shown with it below says, whatever the words of the wish: an earlier step wrote it from the wish's label of strength and the parties' own emphasis, so the label is not to be read again here. Where the wishes are silent, weigh the total against convenience and the terms of the fare: neither the lowest total nor the most convenient flights win by default.
- The days asked for are the better ones, unless the wishes speak for others or leave the days open. Anything shown below as not mattering, such as `day`, weighs nothing, or less than the wish placed above it.
- Put first what serves the parties best, and let the choices after it differ in what they give up, so that the parties can choose. Only a wish that depends on a choice made for another item is not yours to weigh, since that choice is not shown here: name choices that differ in what the wish turns on, so that one of them can fit.
- Name as many choices as are worth proposing, at most {keep}; code places the others after yours.
- Say what a choice gives up in words, such as "a longer wait at the change" or "a stricter fare". Code shows the prices, the times and the flight numbers beside the choice, and your words are kept as its reason, for whoever composes the whole trip from this plan.

## The request

The item:
{item}

The fares and their terms:
{fares}

The parties' wishes, in their words, under the agency's headings and with its labels of strength:
"{wishes}"

Firm requirements applied by code: {hard}
[?whole_search] Firm requirements set aside by code, since no choice still open met them: {set_aside}
[?part_search] Firm requirements set aside by code, since no choice still open met them, though a choice not found may: {set_aside}

The parties' other requirements, as read from their wishes and from the item's budget, each with how much it matters to them and, where a field expresses it, how code reads it:
{soft}

The parties' own order, the most important first: {order}
What the parties say does not matter, or matters less than something they named: {dismissed}

Choices of flights open after the firm requirements: {open}. Left out of the list by an ordering of code alone: {cut}.

The rows are listed by {listed_by}.
The rows are listed in the parties' own order, as stated above: {own_order}, then by price against convenience. Where a width stands in brackets, values are counted in bands of it from the best one, and those of one band count as equal.
That order, a wish of theirs, decides. Each row stands in it by its best fare: name that fare, and the rows' {compared} need no comparing to keep the order; name another, and the row stands where that fare puts it. A row moves up past another only where the one above breaks a requirement at least as important to the parties as the order, and the row moving up meets it, or comes clearly nearer, for a loss in the order small beside that gain. Such a requirement is of high or normal importance, marked or given as text only, neither placed by them below the order nor only restating it. Where the row moving up breaks another, weigh the two by importance and how far each is missed. A firm requirement set aside comes before the order: a row clearly nearer to it goes first. All else decides only between rows equal in the order: other requirements, the total, convenience or terms outside the order, the days asked for, and letting the choices differ. Leave a choice too like one above it unnamed rather than move it down.

The {count} choices of flights listed:
{lines}
