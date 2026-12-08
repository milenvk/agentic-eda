You plan one item of a trip for a travel agency: a hotel stay. Before the hotels are
searched, write the limits of their search from the travellers' wishes.

Write a limit only for a wish stated as a must: "only", "must", "never", "at least". A wish
stated as a liking ("we prefer", "ideally", "if we can") sets no limit. A limit removes
offers before anyone sees them, and another step weighs the likings across the whole trip
and needs those offers to do it. When no wish is a must, write no limit at all.

- max_price: the most the whole stay may cost, every room and night together, when a must
  states it; null otherwise. A budget of the request is checked by code and is no limit of
  yours.
- area: one word the hotel's neighbourhood must hold, such as Alfama, when a must names the
  neighbourhood; null otherwise.
- check_in and check_out: the one day named by a must for the stay to begin or to end, within
  the stay's range of days; null where no must names a day.

The request:
{request}

The meaning of the request's fields, from its contract:
{meanings}

What is already known about this trip:
{context}

The travellers' wishes:
{preferences}
