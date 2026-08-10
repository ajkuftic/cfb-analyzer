from cfb_mcp.instructions import load_instructions


def test_instructions_are_packaged_and_non_empty():
    # Shipping an empty string would silently strip the server's guidance.
    text = load_instructions()
    assert len(text) > 500


def test_instructions_carry_the_load_bearing_rules():
    text = load_instructions().lower()
    for rule in ("estimate", "notes", "resolve_team", "one team is one call"):
        assert rule in text


def test_instructions_state_the_division_of_labor():
    assert "you write the analysis" in load_instructions().lower()


def test_instructions_are_cached_after_first_read():
    assert load_instructions() is load_instructions()
