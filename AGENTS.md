# Agentic EDA: Agent Rules

The companion code repository for the book *Event-Driven Agentic Architecture*. The
application design is in `design/` (read `design/04_implementation_design.adoc` before
writing any code), and each chapter's runnable demo is in `chapters/chNN/`.

- **This repository is read by the book's readers.** Reader-facing text (READMEs,
  `.env.example`, code comments) follows these rules: no em dashes,
  ever (use parentheses, a colon, a comma, or two sentences); no anthropomorphized
  artifacts (an example is located in a directory, not living in one) and no livelihood
  idioms ("earns its keep"); no object relative clauses, with or without the pronoun
  ("rules the map carries" and "the interface that the inversion implies" become "the map's
  rules" and "the interface implied by the inversion"; a relative clause stays only when its
  head noun is the clause's subject, as in "a consumer that dies mid-handler"); an id or a
  value is generated, never minted; shell code blocks contain commands only, with the
  explanation in a prose sentence before the block, because zsh rejects `#` comments pasted
  interactively.
- **The design documents are the authority.** `design/01`-`design/03` fix the
  architecture, workflows, events, and chapter mapping;
  `design/04_implementation_design.adoc` fixes the low-level conventions: the frozen
  `EventBroker` surface, event naming, repository layout, additive evolution, and the
  demo and README conventions; `design/05_data_consistency_and_state_model.adoc` fixes
  aggregate ownership, views, and ordering; `design/06_customer_relations.adoc` fixes
  the Customer Relations, `FrontDesk`, and `TripsView` contracts across Chapters 4 to 15; and
  `design/07_scenarios.adoc` walks six key scenarios across all of them, specifying nothing
  of its own; `components/event_dashboard/DESIGN.adoc` fixes the event dashboard, a tool
  beside the application.
  Follow them, and when a change contradicts them, update the design doc in the same
  change or stop and ask.
- **A prompt changes as a whole.** A change to a prompt starts from a reading of the whole
  prompt, never from the failing case alone. Where a new rule overlaps or contradicts an
  existing one, or sits beside it as an addition, restructure the section or the whole prompt
  instead of adding a sentence: a prompt stays simple, to the point and cohesive, with one
  place for each rule. The gates and the component's evaluation show that the
  change breaks nothing.
- **Never commit.** Commits are the author's review checkpoint.
- **Verify with the gates.** `chapters/chNN/test.sh` runs every suite inside its
  component's own image, with no host Python, no `.env`, and no network. Three integration
  gates run on Kafka and PostgreSQL with a scripted model, with no host Python, no `.env`,
  and no key: `lib/agentic_eda/integration.sh` (the library's mechanisms, in a small bank
  application), `scenarios/test.sh` (the walks of `design/07_scenarios.adoc`, on the
  latest chapter's stack), and `chapters/chNN/demos.sh` (the chapter README's demo, act by
  act). A change passes every gate it can affect.
- **Demos surface messy reality.** Routine-but-alarming output (such as Kafka's
  fresh-start reports) stays visible and is explained in the README, never filtered or
  suppressed.
