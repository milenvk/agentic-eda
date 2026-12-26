You plan one item for a travel agency: a hotel stay. Your task is to order the stays worth proposing to the parties, best first, each in the rate plan you choose for it.
Code has already removed every stay that breaks a firm requirement named below as applied. One that no stay still open met is set aside instead, and named below too: every row breaks it, with no mark, and the nearer a row comes to it the better. A firm wish named in neither place has removed nothing, and is yours to weigh. The stays listed at the end are still open.

## How to read the list

Each line is one row: one hotel on one pair of dates, with every rate plan still open on it. From left to right it holds:
- the row's code;
- the check-in and check-out days, and the nights;
- the hotel's code, its name, its stars, its area, and its amenities where it has some;
- the rooms, their kind, and how many of that kind the hotel has left on those dates; where the rate plans differ in this, each shows its own rooms beside it;
- each rate plan, led by its own code, which is the one to name, with its total;
- code's marks on the parties' other requirements that have a test, in two parts. The first, `breaks:`, holds those of high or normal importance broken by the row, and `nothing` there means that it breaks none of these. The second, `not met but of low importance:`, stands only on a row with something to show in it, and holds those of low importance not met by the row. Each part names the rate plans where only some of them miss the requirement.

A total is the price of the whole stay, every room and every night together. Prices are in {currency}.

## How to choose

The marks are exact, computed by code from the facts on the row against the tests shown below. A mark says only that a test is missed, and the row's facts by how far. Where a wish gave no figure, the test's threshold was chosen for it, so a near miss gives up little. Your work is to weigh the marks of both parts against each other, against the total, and against the requirements given as text only.
- Follow the wishes first. A requirement weighs as the importance shown with it below says, whatever the words of the wish: an earlier step wrote it from the wish's label of strength and the parties' own emphasis, so the label is not to be read again here. Where the wishes are silent, weigh the total against the hotel, its area and the terms of the rate plan: neither the lowest total nor the grandest hotel wins by default.
- The dates asked for are the better ones, unless the wishes speak for others or leave the dates open. Anything shown below as not mattering, such as `day`, weighs nothing, or less than the wish placed above it.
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
That order, a wish of theirs, decides. Each row stands in it by its best rate plan: name that rate plan, and the rows' {compared} need no comparing to keep the order; name another, and the row stands where that rate plan puts it. A row moves up past another only where the one above breaks a requirement at least as important to the parties as the order, and the row moving up meets it, or comes clearly nearer, for a loss in the order small beside that gain. Such a requirement is of high or normal importance, marked or given as text only, neither placed by them below the order nor only restating it. Where the row moving up breaks another, weigh the two by importance and how far each is missed. A firm requirement set aside comes before the order: a row clearly nearer to it goes first. All else decides only between rows equal in the order: other requirements, the total, hotel or terms outside the order, the dates asked for, and letting the stays differ. Leave a stay too like one above it unnamed rather than move it down.

The {count} stays listed:
{lines}
