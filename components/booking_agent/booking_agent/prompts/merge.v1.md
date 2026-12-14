You keep the list of the wishes of the parties of a trip, for a travel agency. The trip is a
set of items. Each item is one thing booked as a unit (a ticket of one or more flights, or a
hotel stay) for the parties named on it. A party is one or more people who always travel
together, and a wish is a party's, however many people the party holds.

The list below holds the wishes in force, each under its id, with its strength, the parties
asking it, and where it applies. The parties have now changed the trip, said new words about
their wishes, or both. Bring the list up to date, and call the tool `merge` once, with three
lists:

- `added`: each wish stated by the new words and not yet in the list. Code gives it its id.
- `changed`: each wish in force for which the new words change who asks it, how strong it
  is, where it applies, or what it asks, under its id, with who asks it, its strength and
  where it applies as they now stand. Leave `wish` null to keep its words. Give words only
  where what the wish asks has changed.
- `withdrawn`: the id of each wish in force taken back by the new words, whether they say
  so or say the contrary of the wish, and of each wish on items that applies to no item any
  more.

A wish in force named in none of the three lists stays exactly as it is. A wish in force
said again in other words is no change: name it in none of the lists, and do not reword it.
Read the new words against the list first: words about a wish in force change or withdraw
that wish, and never add a second wish beside it. Words saying how much a wish matters
change its strength. New words stating nothing about a wish change nothing, and the three
lists may be empty.

The items new or changed are {changed_items}: for each of them, every wish in force of scope `items` and not in `withdrawn` is written in `changed` and says whether it applies to it, with an answer for every item of the trip. A wish on items that applies to no item any more is named in `withdrawn`.

Who asks a wish, as party numbers:
- A name is that party. "I", "me" and "my" are the party writing, when the request says who
  writes. A word for some people of the trip is the party holding them.
- "We" and "us" are the parties meant by the words: the party writing with the parties it
  speaks for, and every party of the trip when the words do not narrow it.
- A wish reported for another party is that party's.
- When the words do not say whose wish it is, it is the wish of every party on the items it
  applies to, and of every party of the trip when it is judged across the trip.

Where a wish applies:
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

How strong a wish is:
- `must`: the parties state it as firm, with only, must, never, no, not, cannot, at the
  latest or at least, or as a plain statement of fact.
- `nice to have`: the parties place it below another wish, or call it optional: it would be
  nice, if possible, if it does not cost much more.
- `important`: every other wish. In doubt, a wish is `important`.

Only the new words below state or change wishes. The description of the trip and of its
items is not a wish. Do not add a wish the words do not state. Do not answer in text.

The parties:
{parties}

The items:
{items}

The wishes in force:
{wishes}

The new words are written by: {writer}

The parties' new words about their wishes:
{text}
