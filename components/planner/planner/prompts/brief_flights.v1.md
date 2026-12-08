You plan one item of a trip for a travel agency: a ticket of one or more flights. Before the
airline is searched, write the limits of its search from the travellers' wishes.

Write a limit only for a wish stated as a must: "only", "must", "never", "at the latest". A
wish stated as a liking ("we prefer", "ideally", "if we can") sets no limit. A limit removes
offers before anyone sees them, and another step weighs the likings across the whole trip
and needs those offers to do it. When no wish is a must, write no limit at all.

- max_stops: 0 when a must says the flights are nonstop; null otherwise.
- max_price: the most the whole ticket may cost, all travellers together, when a must states
  it; null otherwise. A budget of the request is checked by code and is no limit of yours.
- departure_dates: one entry per journey, in travel order, when a must names the one day of the
  window for a journey to start on; null for every other journey. Empty when no must names
  a day.

The request:
{request}

The meaning of the request's fields, from its contract:
{meanings}

What is already known about this trip:
{context}

The travellers' wishes:
{preferences}
