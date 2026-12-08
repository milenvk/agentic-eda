"""In-memory adapter for the StateView, for tests and nothing else."""

from .state_view import holds, require_a_count, require_json_scalars


class InMemoryStateView:
    """The view over an in-memory state store's rows, for tests."""

    def __init__(self, store) -> None:
        self._store = store

    async def get(self, id: int) -> dict | None:
        row = self._store.rows.get(id)
        return dict(row["state"]) if row and row["version"] > 0 else None

    async def find(self, *, last: int | None = None, **values) -> list[dict]:
        require_a_count(last)
        require_json_scalars(values)
        states = [
            dict(row["state"])
            for _, row in sorted(self._store.rows.items())
            if row["version"] > 0 and all(holds(row["state"], k, v) for k, v in values.items())
        ]
        return states if last is None else states[-last:]
