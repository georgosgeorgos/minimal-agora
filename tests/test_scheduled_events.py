"""Deadlines fire on their step, not by chance (#86)."""

import random

from minimal_agora.models import WildcardEvent
from minimal_agora.termination import roll_wildcard


def test_scheduled_event_fires_only_on_its_step():
    deadline = WildcardEvent(name="deadline", at_step=1, probability=0.0)
    chance = WildcardEvent(name="chance", probability=100.0)
    events = [chance, deadline]

    assert roll_wildcard(events, 10, step_num=1, warmup=0.5, rng=random.Random(0)) == deadline
    for step in (6, 7, 9):
        assert roll_wildcard(events, 10, step_num=step, rng=random.Random(0)) == chance
    assert roll_wildcard([deadline], 10, step_num=2) is None
