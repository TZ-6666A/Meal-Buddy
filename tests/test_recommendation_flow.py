import json

import pytest

from app.models import DecisionSession
from app.services import decision
from app.services.meal_assistant import preference_constraints


def _chat(client, endpoint, message):
    response = client.post(endpoint, json={"message": message})
    assert response.status_code == 200
    if endpoint.endswith("/stream"):
        return [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")][-1]
    return response.json()


@pytest.mark.parametrize("topic", ["花生、虾", "花生和虾", "我对花生、虾过敏"])
def test_saved_allergy_list_is_read_in_full(topic):
    constraints, _ = preference_constraints([("allergy", topic, f"过敏{topic}")])
    assert constraints.blocked == ("花生", "虾")


@pytest.mark.parametrize("endpoint", ["/api/v1/chat", "/api/v1/chat/stream"])
def test_long_term_allergies_and_one_meal_exclusions_are_distinct(client, monkeypatch, endpoint):
    monkeypatch.setattr(decision, "COOK_DISHES", [
        ("花生炒肉", set(), 8, set()), ("清炒虾仁", set(), 8, set()),
        ("辣椒炒鸡", set(), 8, set()), ("清炒菠菜", set(), 12, set()),
    ])
    result = _chat(client, endpoint, "我对花生、虾过敏，今晚不想吃辣，推荐一道菜")
    assert result["reply"] == "可以做清炒菠菜，大约 12 分钟。"
    prefs = client.get("/api/v1/preferences").json()
    assert {(p["kind"], p["topic"]) for p in prefs} == {("allergy", "花生"), ("allergy", "虾")}
    for message in ("花生过敏？", "炒蛋怎么做，能不放葱吗？", "今晚不放葱，推荐一道菜", "我不吃辣吗？"):
        _chat(client, endpoint, message)
    assert client.get("/api/v1/preferences").json() == prefs


@pytest.mark.parametrize("suffix", ["", "/stream"])
def test_saved_health_goal_is_the_recipe_default_but_not_an_override(client, suffix):
    assert client.post("/api/v1/preferences", json={"kind": "goal", "topic": "控糖", "text": "控糖"}).status_code == 201
    for choices, expect_sugar in [({}, False), ({"condition": ""}, True)]:
        result = client.post(f"/api/v1/recommendations{suffix}", json={"ingredients": ["番茄"], **choices})
        assert result.status_code == 200
        data = result.json() if not suffix else [
            json.loads(line[6:]) for line in result.text.splitlines() if line.startswith("data: ")
        ][-1]["payload"]
        assert ("糖拌番茄" in {recipe["name"] for recipe in data["recipes"]}) is expect_sugar


def test_restore_hides_old_result_and_redraw_keeps_history(client, monkeypatch, dev_user_id):
    monkeypatch.setattr(decision, "COOK_DISHES", [
        ("花生炒肉", set(), 10, set()), ("清炒虾仁", set(), 10, set()),
        ("清蒸鲈鱼", set(), 35, set()), ("清炒菠菜", set(), 12, set()),
    ])
    with client.testing_session() as db:
        record = DecisionSession(user_id=dev_user_id, mode="cook", answers={"time": "15"},
                                 drawn=["花生炒肉"], finished=True)
        db.add(record)
        db.commit()
        sid = record.id
    url = f"/api/v1/decisions/{sid}"
    assert client.get(url).json()["selected_dish"] == "花生炒肉"
    pref = client.post("/api/v1/preferences", json={"kind": "allergy", "topic": "花生、虾", "text": "过敏花生、虾"})
    assert pref.status_code == 201
    invalidated = client.get(url).json()
    assert invalidated["selected_dish"] == invalidated["result"] == ""
    assert invalidated["can_draw"] and invalidated["draws"] == 1
    assert client.post(f"{url}/pick", params={"choice": "清炒虾仁"}).status_code == 422
    updated = client.post(f"{url}/again").json()
    assert updated["selected_dish"] == "清炒菠菜" and updated["cook_minutes"] == 12
    assert not updated["can_draw"] and updated["draws"] == 2
    with client.testing_session() as db:
        assert db.get(DecisionSession, sid).drawn == ["花生炒肉", "清炒菠菜"]


def test_pick_only_accepts_shown_alternatives_and_redraw_does_not_repeat(client, monkeypatch):
    monkeypatch.setattr(decision, "COOK_DISHES", [
        (dish, {"stir"}, minutes, set()) for dish, minutes in [
            ("番茄炒蛋", 10), ("清炒菠菜", 10), ("清炒小白菜", 10),
            ("清炒生菜", 10), ("清炒油麦菜", 10), ("清蒸鲈鱼", 30),
        ]
    ])
    sid = client.post("/api/v1/decisions", params={"mode": "cook", "condition": ""}).json()["session_id"]
    url = f"/api/v1/decisions/{sid}"
    assert client.post(f"{url}/pick", params={"choice": "番茄炒蛋"}).status_code == 422
    answer = lambda option: client.post(f"{url}/answer", params={"option": option}).json()
    assert answer("15")["step"] == 1
    first = answer("stir")
    shown = first["alternatives"]
    assert len(shown) == 3 and "清蒸鲈鱼" not in shown
    others = {row[0] for row in decision.COOK_DISHES} - set(shown) - {first["selected_dish"]}
    for dish in others:
        assert client.post(f"{url}/pick", params={"choice": dish}).status_code == 422
    selected = client.post(f"{url}/pick", params={"choice": shown[0]}).json()
    assert selected["selected_dish"] == shown[0]
    third = client.post(f"{url}/again").json()
    assert third["session_id"] == sid and third["draws"] == 3
    assert third["selected_dish"] not in {first["selected_dish"], shown[0], "清蒸鲈鱼"}
    assert third["cook_minutes"] == 10 and client.get("/api/v1/preferences").json() == []
