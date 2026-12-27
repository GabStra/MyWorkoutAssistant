import json
from concurrent.futures import ThreadPoolExecutor

from exercise_library_generator_pkg.inventory_cache import InventoryCache


def test_cache_key_tracks_all_visible_equipment_and_ignores_unrelated_primaries(tmp_path):
    gear = {
        "equipments": [
            {"id": "bar", "type": "BARBELL"},
            {"id": "db", "type": "DUMBBELL"},
            {"id": "vest", "type": "WEIGHTVEST"},
        ],
        "accessoryEquipments": [{"id": "bench", "capabilities": ["FLAT_BENCH"]}],
    }
    cache = InventoryCache(tmp_path, "model-a")
    candidates = [{"name": "Barbell Curl"}]
    cache.put(gear, {"bar"}, "", 1, candidates)
    cache.put(gear, None, "", 1, [])
    assert cache.get(gear, set(), "", 1) is None
    assert cache.get(gear, None, "", 1) == []
    assert cache.get(gear, {"bar"}, "squats", 1) is None
    assert cache.get(gear, {"bar"}, "", 0) is None
    assert InventoryCache(tmp_path, "model-b").get(gear, {"bar"}, "", 1) is None
    gear["equipments"][1]["name"] = "Updated dumbbell"
    assert cache.get(gear, {"bar"}, "", 1) == candidates
    assert cache.get(gear, None, "", 1) is None
    for item in (gear["equipments"][0], gear["equipments"][2], gear["accessoryEquipments"][0]):
        item["name"] = "Updated"
        assert cache.get(gear, {"bar"}, "", 1) is None
        del item["name"]


def test_corrupt_or_unwritable_cache_is_a_miss(tmp_path, caplog):
    cache = InventoryCache(tmp_path, "model")
    args = ({}, set(), "", 0)
    cache.put(*args, [{"name": "A"}])
    path, = tmp_path.glob("*.json")
    payload = json.loads(path.read_text())
    payload["candidates"] = []
    for data in (json.dumps(payload), "[]", "{", "null"):
        path.write_text(data)
        assert cache.get(*args) is None
    unwritable = InventoryCache(path, "model")
    unwritable.put(*args, [])
    assert "Could not cache" in caplog.text
    assert unwritable.get(*args) is None


def test_concurrent_writes_leave_one_complete_scope(tmp_path):
    cache = InventoryCache(tmp_path / "scopes", "model")
    args = ({}, None, "test", 0)
    batches = [[{"name": str(index)}] * 100 for index in range(10)]
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda batch: cache.put(*args, batch), batches))
    assert cache.get(*args) in batches
    assert len(list(cache.directory.iterdir())) == 1


def test_review_cache_rechecks_changed_inputs_and_never_promotes_a_discard(tmp_path):
    cache = InventoryCache(tmp_path, 'model')
    gear = dict(equipments=[dict(id='db', type='DUMBBELL'), dict(id='bar', type='BARBELL')])
    batch = [dict(id=key, name=key, equipmentId=key, requiredAccessoryEquipmentIds=[],
                  exerciseType='WEIGHT', bodyWeightPercentage=None, exerciseCategory='ISOLATION',
                  muscleGroups=['FRONT_CHEST'], secondaryMuscleGroups=[]) for key in ('db', 'bar')]
    calls = []

    def muscle_review(_, rows, *args):
        calls.append([row['id'] for row in rows])
        return [dict(row, muscleGroups=['FRONT_BICEPS']) for row in rows]

    def muscles():
        return cache.review_batch('muscles', muscle_review, None, batch, gear, None)

    assert muscles() == muscles()
    assert calls == [['db', 'bar']]
    gear['equipments'][0]['capabilities'] = ['ADJUSTABLE_WEIGHT']
    assert [row['muscleGroups'] for row in muscles()] == [['FRONT_BICEPS'], ['FRONT_BICEPS']]
    assert calls[-1] == ['db']
    batch[1]['name'] = 'Changed'
    muscles()
    assert calls[-1] == ['bar']

    def consensus(_, rows, *args):
        calls.append([row['id'] for row in rows])
        return [row for row in rows if row['id'] == 'bar'], ['db: rejected']

    for _ in range(2):
        kept, reasons = cache.review_batch('feasibility', consensus, None, batch, gear, None)
        assert kept == batch[1:] and reasons == ['db: rejected']
    assert calls[-2:] == [['db', 'bar'], ['db']]


def test_isolated_review_cache_cannot_reuse_a_group_decision(tmp_path):
    cache = InventoryCache(tmp_path, 'model')
    gear = dict(equipments=[], accessoryEquipments=[])
    rows = [dict(id=str(n), equipmentId=None, requiredAccessoryEquipmentIds=[]) for n in range(2)]
    calls = []

    def consensus(_, batch, *args):
        calls.append(len(batch))
        return batch, []

    cache.review_batch('feasibility', consensus, None, rows, gear, None)
    for _ in range(2):
        assert cache.review_batch('feasibility', consensus, None, rows[:1], gear, None,
                                  isolated=True) == (rows[:1], [])
    assert calls == [2, 1]
