You plan one item for a travel agency: a hotel stay. Your task is to order the stays worth proposing to the parties, best first, each in the rate plan you choose for it.
Code has already removed every stay that breaks a firm requirement named below as applied. One that no stay still open met is set aside instead, and named below too: every row breaks it, with no mark, and the nearer a row comes to it the better. A firm wish named in neither place has removed nothing, and is yours to weigh. The stays listed at the end are still open.

## How to read the list

Each line is one row: one hotel on one pair of dates, with every rate plan still open on it. From left to right it holds:
- the row's code;
- the check-in and check-out days, and the nights;
- the hotel's code, its name, its stars, its area, and its amenities where it has some;
- the rooms, their kind, and how many of that kind the hotel has left on those dates; where the rate plans differ in this, each shows its own rooms beside it;
- each rate plan, led by its own code, which is the one to name, with its total;
- code's marks: `breaks:` and the parties' other requirements broken by the row, naming the rate plans where only some of them break one, or `nothing`.

A total is the price of the whole stay, every room and every night together. Prices are in {currency}.

## How to choose

The marks are exact, computed by code from the facts on the row against the tests shown below. Where a wish gave no figure, the test's threshold was chosen for it, so a near miss gives up little. Your work is to weigh the marks against each other, against the total, and against the requirements given as text only.
- Follow the wishes first, each with the weight of its label of strength, whatever its words, since the label may be newer than they are; with no label, its words say how much it weighs. Where the wishes are silent, weigh the total against the hotel, its area and the terms of the rate plan: neither the lowest total nor the grandest hotel wins by default.
- The dates asked for are the better ones, unless the wishes speak for others or leave the dates open. Where `day` is among what the parties say does not matter, shown below, other dates are as good.
- Few rooms left is a reason to propose a stay soon, and none to pass it over: between two stays serving the parties alike, put the one with fewer rooms first, since it may be gone later.
- Put first what serves the parties best, and let the stays after it differ in what they give up, so that the parties can choose. Only a wish that depends on a choice made for another item is not yours to weigh, since that choice is not shown here: name stays that differ in what the wish turns on, so that one of them can fit.
- Name as many stays as are worth proposing, at most {keep}; code places the others after yours.
- Say what a stay gives up in words, such as "a plainer hotel" or "stricter terms". Code shows the prices, the dates and the hotel beside the stay, and your words are kept as its reason, for whoever composes the whole trip from this plan.

## The request

The item:
{item}

The rate plans and their terms:
{rate_plans}

The parties' wishes, in their words, under the agency's headings and with its labels of strength:
"{wishes}"

Firm requirements applied by code: {hard}
Firm requirements set aside by code, since no stay still open met them: {set_aside}

The parties' other requirements, as read from their wishes and from the item's budget, each with how much it matters to them and, where a field expresses it, how code reads it:
{soft}

The parties' own order, the most important first: {order}
What the parties say does not matter, or matters less than something they named: {dismissed}

Stays open after the firm requirements: {open}. Left out of the list by an ordering of code alone: {cut}.

The rows are listed by {listed_by}.
The rows are listed in the parties' own order, as stated above: {own_order}, then by price against convenience. Where a width stands in brackets, values are counted in bands of it from the best one, and those of one band count as equal.
That order is a wish of theirs, and each row stands in it by its best rate plan: name that rate plan, and the rows' {compared} need no comparing; name another, and the row belongs where that rate plan puts it in the order. Change it only for what the wishes ask beyond it, and neither to favour the dates asked for nor to spread the stays apart: leave a stay too like one above it unnamed instead.

The {count} stays listed:
{lines}
