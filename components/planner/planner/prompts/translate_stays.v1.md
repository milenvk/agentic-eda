You prepare one item for a travel agency: a hotel stay. Your task is to translate the parties' wishes into four lists for code to run: `hard`, `soft`, `order` and `does_not_matter`.
[?whole_search] Code holds every offer of every pair of dates in the stay's range, and tests them exactly. A later step reads what remains and weighs the other wishes.
{cut_short}

A choice is one offer: one hotel's rooms for one pair of check-in and check-out days in one rate plan. Its total is the price of the whole stay, every room and every night together.

The fields that code can test are listed below, one on a line: the field's name, its level (always "item", since every field is the whole stay's), its type, the operators it takes, what it is, and the values found.

Prices are in {currency}.

## What to translate

Write what the wishes say and nothing more. The budget shown with the item is not yours to translate: code has already written a test for each end of it, and a second one would count it twice. Write a limit on the price only where the wishes themselves state one that the budget does not hold. A limit stated for a night or a room is multiplied by the nights asked for and the rooms of the item, since the total is for the whole stay; where the nights are not fixed, no one total states it exactly, and it goes in `soft`.

## Where each wish goes

Each wish goes in one list: the later step is shown all four. An entry of `hard` or `soft` holds one test of one field, so a wish needing two tests, such as "a gym and a laundry" (`gym` and `laundry`), is two entries. A wish that depends on a choice made for another item, as those judged across several items do, goes in `soft` alone, in words with no test: that choice is not shown here, and any figure would be a guess. A wish under that heading that this item settles by itself is translated like any other.

`hard` takes a requirement only when the parties state it as firm and you are certain which test expresses it, with no threshold of your own choosing. A label of strength says how firm a wish is, whatever its words, since it may be newer than they are. With no label the words say it: "only", "never" and "at the latest" are firm, and so are a limit stated without a hedge, such as "by the 14th", and a plain statement of fact, such as "we are at work through the 9th"; a liking, such as "we would rather" or "ideally", is not, and neither is something simply asked for, such as "a hotel with a gym, please". A wrong hard test can lose the right choice for good, while a missing one only costs the later step some reading. A wish about an area or a feel that no field states exactly is never hard, however firmly it is said, because which hotels fit it is your own reading.

`soft` takes the other requirements.
- Give a requirement a test wherever a field can express it, even a vague one: choose a sensible threshold or set of values, and state it in the reading. Code removes nothing for a soft test and marks the choices that break it, so a concrete value serves the parties better than none. Leave the test null only where no field expresses the requirement, for a wish that depends on another item, or for a pure wish for more or less with no edge to draw: the least or the most of something, where the rule of `order` keeps it here, or a lower price with no limit stated.
- Express a wish about an area or a feel by the hotels whose areas fit it: a test of `hotel` with their codes.
- Importance follows the parties' own emphasis: high for a firm wish kept here, low for one labelled nice to have, and normal where they add none. Where they put one wish above another and neither has a label, the lowest is low, the highest high and any between normal, so that the later step sees which matters more.

`order` takes the wishes for less or more of something with no threshold, where the parties ask for the least or the most to be had, such as "the later we check out, the better" (`check_out`, higher), or put the wish above another. Code lists the choices by the first key, whatever else they offer, and the next key decides only between those the first counts as equal. So a wish for less or more stays in `soft` where it is a liking, or asks for neither the least nor the most, such as "a reasonable price", and is placed above no other; where it is placed below a requirement of `soft`, which a key would overtake; and where the parties ask for two alike and put neither first, since one of two keys always leads. Placed directly below a key, it is the next key all the same.

`does_not_matter` is written in these words: {vocabulary}. `day` stands for the exact days on which the stay begins and ends, and `nights` for its length. Write a word where the parties leave its term open for the whole stay, saying that it does not matter, or that it matters less than something they named. Code then gives that term no weight at all, so a wish asking something of the term, even only less or more of it, stays in the other lists, wherever it is placed. For the same reason, write `nights` only where the length itself is left open: a fixed number of nights on free days is a test of `nights`, with `day` written here.

When in doubt, leave a wish out of `hard`, `order` and `does_not_matter` and keep it in `soft`: code acts on those three as written, while a wish in `soft` is still weighed. A list with nothing to hold is empty, and that is a right answer.

## Examples

- "No more than four nights, and close to the water if that can be had."
  hard: level item, journey null, nights <= 4, reading "four nights or fewer".
  soft: "close to the water" (normal), test: level item, journey null, hotel in the hotels whose areas are described as on or near the water, reading "a hotel on or near the water".
- "Parking matters more to us than breakfast."
  soft: "parking" (high), test: level item, journey null, parking == yes, reading "a hotel with parking"; "breakfast" (low), test: level item, journey null, breakfast_included == yes, reading "breakfast included in the price".
- "The stay is six nights, on any dates, with as many stars as possible."
  hard: level item, journey null, nights == 6, reading "six nights".
  order: stars, higher, journey null, reading "as many stars as possible".
  does_not_matter: day.

## The request

The item:
{item}

The rate plans and their terms:
{rate_plans}

The fields that code can test:
{schema}

The parties' wishes, in their words, under the agency's headings and with its labels of strength:
"{wishes}"
