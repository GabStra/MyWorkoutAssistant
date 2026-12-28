from threading import Event

from exercise_library_generator_pkg import generator


def test_isolated_feasibility_keeps_input_order_and_independent_second_vote(monkeypatch):
    rows = [{"id": key, "name": key} for key in ("first", "second")]
    checkpoint = dict(exerciseDefinitions=rows, equipments=[], accessoryEquipments=[])
    second_done = Event()
    votes = {row["id"]: [] for row in rows}

    def review(client, batch, equipment, caller, *, independent_check=False):
        row, = batch
        key = row["id"]
        votes[key].append(independent_check)
        if key == "first":
            assert second_done.wait(timeout=5)
        elif independent_check:
            second_done.set()
        return batch, []

    monkeypatch.setattr(generator, "_review_feasibility_batch", review)
    result = generator.review_library_feasibility(None, checkpoint, max_workers=2, isolated_reviews=True)
    assert result["exerciseDefinitions"] == rows
    assert votes == {"first": [False, True], "second": [False, True]}


def test_split_keeps_independent_votes_and_reasons_for_names_with_colons(monkeypatch):
    rows = [dict(id=str(i), name=f"Press: {i}") for i in range(2)]

    def review(client, batch, equipment, caller, *, independent_check=False):
        if len(batch) > 1:
            raise ValueError("split this batch")
        row, = batch
        if row["id"] == "1" and independent_check:
            return batch, []
        return [], [row["name"] + (": second" if independent_check else ": first")]

    monkeypatch.setattr(generator, "_review_feasibility_batch", review)
    kept, reasons = generator._review_feasibility_resilient(None, rows, {}, None, independent_check=True)
    assert kept == rows[1:]
    assert reasons == ["Press: 0: first | independently confirmed: Press: 0: second"]
