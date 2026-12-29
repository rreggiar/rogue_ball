import pytest

from rogue_ball.sim.plays import PlayError, load_playbook, parse_play


def test_shipped_plays_load():
    book = load_playbook()
    assert list(book) == ["high pick and roll", "spain pick and roll", "drag screen",
                          "pick and pop", "horns", "wing hand-off", "slip screen", "short roll",
                          "ghost screen", "wing iso", "top iso", "elbow iso", "post entry",
                          "pin down", "floppy", "stagger"]
    assert [p.transition for p in book.values()] == [False, False, True] + [False] * 13
    assert [p.category for p in book.values()] == (["pnr"] * 9 + ["iso"] * 3 + ["post"]
                                                   + ["off ball"] * 3)
    assert [s.trigger.kind for s in book["wing iso"].steps] == ["start", "attack"]
    assert book["post entry"].steps[0].actions[0].do == "post"
    # spec change, 2026-12-18: no step sends the handler over the screen (use_screen is
    # gone); the screen's use is his, so each play's steps after the screen are one fewer
    assert book["pick and pop"].steps[1].actions[0].to_slot == 1
    assert book["horns"].steps[1].actions[1].to_slot == 1
    assert book["short roll"].steps[1].actions[0].do == "short_roll"
    high = book["high pick and roll"]
    assert [s.trigger.kind for s in high.steps] == ["start", "screen_used"]
    assert high.steps[1].trigger.by == 5
    (screen,) = high.steps[0].actions
    assert (screen.do, screen.role, screen.screen_for, screen.side) == ("screen", 5, 1, "right")
    spain = book["spain pick and roll"]
    assert spain.steps[1].actions[1].side == "behind"  # back screen as the roll starts
    # spec change (foot rule): the pop is behind the arc; spec change (deeper arc spots,
    # 2026-12-28): at alignments.ARC_SPOT, 25.5, so the step to the pass keeps it a three
    assert spain.steps[2].actions[0].to == (25.5, 0.0)
    assert all(a.do != "use_screen" for p in book.values() if p.category != "off ball"
               for s in p.steps for a in s.actions)  # only an off-ball cutter is sent


def _one(action=None, trigger="start"):
    return {"name": "t", "steps": [{"trigger": trigger,
                                    "actions": [action or {"do": "roll", "role": 5}]}]}


@pytest.mark.parametrize("data, message", [
    (_one({"do": "flop", "role": 1}), "steps[0].actions[0]: unknown action 'flop'"),
    (_one({"do": "roll", "role": 6}), "role must be 1-5"),
    (_one({"do": "screen", "role": 5, "for": 5}), "cannot screen for himself"),
    (_one({"do": "screen", "role": 5, "for": 1, "side": "up"}), "unknown side 'up'"),
    (_one({"do": "move", "role": 2}), "`to` must be"),
    (_one({"do": "move", "role": 2, "to": {"slot": 7}}), "role must be 1-5"),
    (_one(trigger={"on_catch": 2}), "unknown trigger"),
    ({"steps": []}, "missing `name`"),
])
def test_bad_plays_fail_loudly(data, message):
    with pytest.raises(PlayError, match="file.toml") as err:
        parse_play(data, "file.toml")
    assert message in str(err.value)


def test_a_spot_can_name_an_alignment_slot():
    play = parse_play(_one({"do": "pop", "role": 2, "to": {"slot": 4}}), "file.toml")
    action = play.steps[0].actions[0]
    assert (action.to, action.to_slot) == (None, 4)


def test_screen_used_trigger_parses():
    play = parse_play(_one(trigger={"screen_used": 5}), "file.toml")
    assert (play.steps[0].trigger.kind, play.steps[0].trigger.by) == ("screen_used", 5)


def test_attack_trigger_parses():
    play = parse_play(_one(trigger={"attack": 1}), "file.toml")
    assert (play.steps[0].trigger.kind, play.steps[0].trigger.by) == ("attack", 1)


def test_a_bad_transition_flag_is_rejected():
    data = {"name": "x", "transition": "yes",
            "steps": [{"trigger": "start", "actions": [{"do": "move", "role": 2, "to": [9, 80]}]}]}
    with pytest.raises(PlayError, match="transition"):
        parse_play(data, "x.toml")


def test_a_bad_category_is_rejected():
    data = {"name": "x", "category": "flex",
            "steps": [{"trigger": "start", "actions": [{"do": "move", "role": 2, "to": [9, 80]}]}]}
    with pytest.raises(PlayError, match="unknown category 'flex'"):
        parse_play(data, "x.toml")
