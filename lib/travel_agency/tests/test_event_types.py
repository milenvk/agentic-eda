"""The catalog as a whole: each event type declared once, and bound by one event class."""

import pkgutil

from agentic_eda.contracts import binding_of
from travel_agency import event_types, events
from travel_agency.events import booking, customer, destination, planning, support

MODULES = [booking, customer, destination, planning, support]


def test_the_five_modules_are_every_module_of_the_catalog():
    names = {module.name for module in pkgutil.iter_modules(events.__path__)}
    assert names == {module.__name__.rpartition(".")[2] for module in MODULES}


def test_every_constant_is_declared_once_and_bound_by_exactly_one_event_class():
    """A constant with no class, a constant declared twice, or a class bound to a type with no
    constant fails the equality."""
    declared = [
        value
        for name, value in vars(event_types).items()
        if name.isupper() and isinstance(value, str)
    ]
    bound = [
        binding_of(cls).type
        for module in MODULES
        for cls in vars(module).values()
        if isinstance(cls, type) and cls.__module__ == module.__name__ and binding_of(cls)
    ]
    assert sorted(declared) == sorted(bound)
