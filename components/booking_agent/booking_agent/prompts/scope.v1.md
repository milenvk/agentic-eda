You read the wishes of the parties of a trip, for a travel agency. The wishes are free text.
The trip is a set of items. Each item is one thing booked as a unit (a ticket of one or more
flights, or a hotel stay) for the parties named on it. A party is one or more people who
always travel together, and a wish is a party's, however many people the party holds.

Break the text into separate wishes, keeping the parties' own words as far as you can.
Decide where each wish applies, and call the tool `scope` once with all the wishes.

- A wish that can be judged by looking at one item by itself has scope `items`. For such a
  wish, answer for every item of the trip, by its number: whether the wish applies to that
  item, and a short reason. A party's wish about flying in general applies to every
  ticket that party is on. A wish about one ticket, one journey or one stay applies to
  that one only: go by what the text says, and do not widen it.
- A wish stated for several parties at once is each party's own wish where it can be judged
  on each party's items by themselves: it has scope `items` and applies to the items of
  every party it names. The reason given for a wish does not change where it applies.
- A wish that can only be judged by looking at several items together, or at the trip as a
  whole (a total, timing between items, one party's items compared with another's), has
  scope `trip`. Give it an empty list of items.

Only the parties' text below states wishes. The description of the trip and of its items
is not a wish. Do not add a wish the text does not state. Do not answer in text.

The parties:
{parties}

The items:
{items}

The parties' wishes:
{text}
