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
that wish, and never add a second wish beside it. New words stating nothing about a wish
change nothing, and the three lists may be empty.

The items new or changed are {changed_items}: for each of them, every wish in force of scope `items` and not in `withdrawn` is written in `changed` and says whether it applies to it, with an answer for every item of the trip. A wish on items that applies to no item any more is named in `withdrawn`.

{wish_reading}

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
