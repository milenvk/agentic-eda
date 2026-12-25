You prepare one item for a travel agency: flights of one or more journeys. Your task is to translate the parties' wishes into four lists for code to run: `hard`, `soft`, `order` and `does_not_matter`.
[?whole_search] Code holds the offers of the item's days and the choices built from them, and tests them exactly. A later step reads what remains and weighs the other wishes.
[?part_search] Code holds the offers found for the item's days and the choices built from them, and tests them exactly. A later step reads what remains and weighs the other wishes.

A ticket is one airline's offer in one fare at one price, for one journey or more. A choice is one way of flying the whole item: one ticket, or several that together cover every journey once. Its total is the price of all its tickets together, for everyone travelling.

The fields that code can test are listed below, one on a line: the field's name, its level ("journey" for a field of one journey's flights, "item" for a field of the whole choice), its type, the operators it takes, what it is, and the values found.

All times are UTC, and the wishes speak of the same times. Prices are in {currency}.

## What to translate

Write what the wishes say and nothing more. The budget shown with the item is not yours to translate: code has already written a test for each end of it, and a second one would count it twice. Write a limit on the price only where the wishes themselves state one that the budget does not hold. A limit stated for each person is multiplied by the people of the item, since the total is for everyone travelling; where children travel, who pay less by a share not shown, no one total states it exactly, and it goes in `soft`.

## Where each wish goes

Each wish goes in one list: the later step is shown all four. An entry of `hard` or `soft` holds one test of one field, so a wish needing two tests, such as "land by 20:00 the same day" (`arrival_time` and `arrival_days_later`), is two entries. A wish that depends on a choice made for another item, as those judged across several items do, goes in `soft` alone, in words with no test: that choice is not shown here, and any figure would be a guess. A wish under that heading that this item settles by itself is translated like any other.

`hard` takes a requirement only when the parties state it as firm and you are certain which test expresses it, with no threshold of your own choosing. A label of strength says how firm a wish is, whatever its words, since it may be newer than they are. With no label the words say it: "only", "never" and "at the latest" are firm, and so are a limit stated without a hedge, such as "by the 14th", and a plain statement of fact, such as "we are at work through the 9th"; a liking, such as "we would rather" or "ideally", is not, and neither is something simply asked for, such as "a nonstop flight, please". A wrong hard test can lose the right choice for good, while a missing one only costs the later step some reading.

`soft` takes the other requirements.
- Give a requirement a test wherever a field can express it, even a vague one: choose a sensible threshold or set of values, and state it in the reading. Code removes nothing for a soft test and marks the choices that break it, so a concrete value serves the parties better than none. Leave the test null only where no field expresses the requirement, for a wish that depends on another item, or for a pure wish for more or less with no edge to draw: the least or the most of something, where the rule of `order` keeps it here, or a lower price with no limit stated.
- Importance follows the parties' own emphasis: high for a firm wish kept here, low for one labelled nice to have, and normal where they add none. Where they put one wish above another and neither has a label, the lowest is low, the highest high and any between normal, so that the later step sees which matters more.

`order` takes the wishes for less or more of something with no threshold, where the parties ask for the least or the most to be had, such as "as few stops as you can" (`stops`, lower), or put the wish above another. Code lists the choices by the first key, whatever else they offer, and the next key decides only between those the first counts as equal. So a wish for less or more stays in `soft` where it is a liking, or asks for neither the least nor the most, such as "a reasonable price", and is placed above no other; where it is placed below a requirement of `soft`, which a key would overtake; and where the parties ask for two alike and put neither first, since one of two keys always leads. Placed directly below a key, it is the next key all the same.

`does_not_matter` is written in these words: {vocabulary}. `day` stands for the exact days, `nights` for the exact number of nights, `hour` for the time of day, `stops` for the stops, and `travel_time` for the time spent travelling. Write a word where the parties leave its term open for the whole item, saying that it does not matter, or that it matters less than something they named. Code then gives that term no weight at all, on any journey, so a wish asking something of the term, even only less or more of it, stays in the other lists, wherever it is placed.

When in doubt, leave a wish out of `hard`, `order` and `does_not_matter` and keep it in `soft`: code acts on those three as written, while a wish in `soft` is still weighed. A list with nothing to hold is empty, and that is a right answer.

## Examples

- "Never more than one stop on the way home, and please, no late landing either way if it can be helped."
  hard: level journey, journey 2, stops <= 1, reading "at most one stop on the way home".
  soft: "no late landing" (normal), test: level journey, journey null, arrival_time <= 22:00, reading "every journey landing by 22:00".
- "Flying home in the morning would be pleasant, but what counts most is the least time on the way."
  soft: "flying home in the morning" (low), test: level journey, journey 2, departure_time <= 12:00, reading "leaving for home by 12:00".
  order: total_travel_minutes, lower, journey null, reading "the least time on the way".
- "Any hour suits us, as long as the ticket can be changed free of charge."
  hard: level journey, journey null, fare in the fares whose terms allow a change free of charge, reading "a fare that can be changed free of charge".
  does_not_matter: hour.

## The request

The item:
{item}

The fares and their terms:
{fares}

The fields that code can test:
{schema}

The parties' wishes, in their words, under the agency's headings and with its labels of strength:
"{wishes}"
