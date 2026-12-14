import asyncio
import json
from types import SimpleNamespace

import pytest

from app.models import PreferenceNote
from app.services import decision, meal_assistant, nearby
from app.services.meal_assistant import DietAgent, preference_constraints, summarize_older_history, time_budget
from test_chat_stream import FakeStreamClient, _chunk


LEGACY_TOPIC = "不吃辣、最好20分钟内能做好"


def _legacy_preference(client, user_id):
    with client.testing_session() as db:
        note = PreferenceNote(user_id=user_id, kind="like", topic=LEGACY_TOPIC, text=f"爱吃{LEGACY_TOPIC}")
        db.add(note)
        db.commit()
        return note.id


def _events(res):
    assert res.status_code == 200
    return [json.loads(line[5:].strip()) for line in res.text.splitlines() if line.startswith("data:")]


@pytest.mark.parametrize(("text", "minutes"), [
    ("不吃辣、最好２０分钟内能做好", 20), ("最多二十五分钟", 25), ("半小时内", 30),
    ("控制在1.5小时", 90), ("一小时二十分钟内", 80), ("最多一个半小时", 90),
    ("二十分钟能做完的", 20), ("至少20分钟", None),
    ("我就 10 分钟", 10), ("我只有10分钟做饭", 10),
    ("这道菜要炖45分钟", None), ("经常做20分钟的菜", None),
    ("没多久就20分钟", None), ("20分钟", None),
])
def test_time_budget_only_reads_clear_limits(text, minutes):
    assert time_budget(text) == minutes


def test_preference_snapshot_includes_old_constraints_but_caps_soft_notes():
    rows = [("like", f"食材{i}", f"爱吃食材{i}") for i in range(25)]
    rows += [("like", "喜欢辣椒炒肉", "爱吃辣椒炒肉"), ("like", LEGACY_TOPIC, f"爱吃{LEGACY_TOPIC}")]
    constraints, notes = preference_constraints(rows)
    assert constraints.blocked == ("辣",)
    assert constraints.max_minutes == 20
    assert len(notes) == 8
    assert all(LEGACY_TOPIC not in note for note in notes)
    assert not preference_constraints([rows[-2]])[0].blocked
    assert "辣" not in summarize_older_history([{"content": "我不吃辣"}])


@pytest.mark.parametrize("separator", ["、", "，", " ", ""])
def test_compound_preference_preserves_both_constraints(client, separator):
    topic = f"不吃辣{separator}最好20分钟内能做好"
    payload = {"kind": "like", "topic": topic, "text": f"爱吃{topic}"}
    old, _ = preference_constraints([("like", topic, f"爱吃{topic}")])
    assert old == meal_assistant.ChatConstraints(("辣",), 20)
    first = client.post("/api/v1/preferences", json=payload)
    second = client.post("/api/v1/preferences", json=payload)
    assert first.status_code == second.status_code == 201
    assert first.json() == second.json()
    assert first.json()["kind"] == "avoid"
    assert first.json()["topic"] == first.json()["text"] == topic
    assert client.post("/api/v1/preferences", json={**payload, "kind": "typo"}).status_code == 422


@pytest.mark.parametrize("message", ["今晚吃什么", "今晚做什么菜", "给我推荐一道快手菜"])
def test_legacy_preference_filters_all_chat_recommendation_routes(client, dev_user_id, message):
    note_id = _legacy_preference(client, dev_user_id)
    res = client.post("/api/v1/chat", json={"message": message})
    assert res.status_code == 200
    options = [f"可以做{name}，大约 {minutes} 分钟。" for name, minutes in decision.ranked_cook_options(20, "", ["辣"])]
    assert res.json()["reply"] in options
    assert client.delete(f"/api/v1/preferences/{note_id}").status_code == 204
    res = client.post("/api/v1/chat/stream", json={"message": "今晚吃什么"})
    assert _events(res)[-1]["source"] == "rule"


class FakeChatClient:
    def __init__(self, reply):
        self.reply = reply
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))
        self.messages = None

    async def create(self, **kwargs):
        self.messages = kwargs["messages"]
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=self.reply))])


@pytest.mark.parametrize(("preference_mode", "message", "model_reply", "source"), [
    ("compound", "今晚晚饭安排一下", "麻婆豆腐", "fallback"),
    ("compound", "今晚想吃得清淡点", "清蒸鲈鱼", "fallback"),
    ("separate", "今晚晚饭安排一下", "麻婆豆腐", "fallback"),
    ("separate", "今晚想吃得清淡点", "番茄炒蛋", "llm"),
])
def test_saved_preferences_apply_to_sync_and_stream_recommendations(
    client, monkeypatch, fake_settings, preference_mode, message, model_reply, source,
):
    monkeypatch.setattr(decision, "COOK_DISHES", [
        ("麻婆豆腐", {"stir"}, 10, set()), ("清蒸鲈鱼", {"steam"}, 30, set()),
        ("番茄炒蛋", {"stir"}, 20, set()),
    ])
    preferences = (
        [{"kind": "like", "topic": "不吃辣 最好20分钟内能做好", "text": "爱吃不吃辣 最好20分钟内能做好"}]
        if preference_mode == "compound" else [
            {"kind": "avoid", "topic": "辣", "text": "不吃辣"},
            {"kind": "goal", "topic": "20分钟", "text": "目标20分钟"},
        ]
    )
    saved = [client.post("/api/v1/preferences", json=payload) for payload in preferences]
    assert all(res.status_code == 201 for res in saved)
    assert client.get("/api/v1/preferences").json() == [res.json() for res in reversed(saved)]

    sync = FakeChatClient(model_reply)
    monkeypatch.setattr(meal_assistant, "get_chat_client", lambda settings: sync)
    res = client.post("/api/v1/chat", json={"message": message})
    expected = "可以做番茄炒蛋，大约 20 分钟。"
    assert res.status_code == 200
    assert (res.json()["reply"], res.json()["source"]) == (expected, source)

    stream = FakeStreamClient([_chunk(model_reply[:2]), _chunk(model_reply[2:])])
    monkeypatch.setattr(meal_assistant, "get_chat_client", lambda settings: stream)
    events = _events(client.post("/api/v1/chat/stream", json={"message": message}))
    assert events[-1]["stage"] == "done"
    assert (events[-1]["reply"], events[-1]["source"]) == (expected, source)
    assert [evt["text"] for evt in events[:-1]] == ([expected] if source == "llm" else [])
    assert [evt["stage"] for evt in events[:-1]] == (["delta"] if source == "llm" else [])
    for messages in (sync.messages, stream.kwargs["messages"]):
        constraints = json.loads(messages[2]["content"].split("\n", 1)[1])
        assert constraints["avoid"] == ["辣"]
        assert constraints["max_cook_minutes"] == 20
        assert constraints["approved_dishes"] == [{"name": "番茄炒蛋", "minutes": 20}]
    history = client.get("/api/v1/chat/history").json()
    assert [row["content"] for row in history] == [message, expected, message, expected]


@pytest.mark.parametrize(("raw", "expected_source"), [
    ("清炒菠菜", "llm"), ("推荐重辣水煮牛肉，40分钟", "fallback"),
    ("清炒菠菜，也可以试试三日炖粥", "fallback"), ("红烧肉", "fallback"),
])
def test_sync_chat_validates_choice_and_uses_catalog_minutes(client, dev_user_id, monkeypatch, fake_settings,
                                                           raw, expected_source):
    _legacy_preference(client, dev_user_id)
    model = FakeChatClient(raw)
    monkeypatch.setattr(meal_assistant, "get_chat_client", lambda settings: model)
    res = client.post("/api/v1/chat", json={"message": "今晚做什么菜"})
    data = res.json()
    assert res.status_code == 200
    assert data["source"] == expected_source
    assert "水煮牛肉" not in data["reply"] and "40分钟" not in data["reply"]
    assert data["reply"] in {f"可以做{name}，大约 {mins} 分钟。" for name, mins in decision.ranked_cook_options(20, "", ["辣"])[:8]}
    assert '"max_cook_minutes": 20' in model.messages[2]["content"]
    assert client.get("/api/v1/chat/history").json()[-1]["content"] == data["reply"]


@pytest.mark.parametrize(("chunks", "fail_after", "source"), [
    (["水煮", "牛肉45分钟"], None, "fallback"),
    (["清炒", "菠菜"], 1, "fallback"),
    (["清炒", "菠菜"], None, "llm"),
])
def test_constrained_stream_never_displays_raw_model_text(client, dev_user_id, monkeypatch, fake_settings,
                                                         chunks, fail_after, source):
    _legacy_preference(client, dev_user_id)
    fake = FakeStreamClient([_chunk(part) for part in chunks], fail_after=fail_after)
    monkeypatch.setattr(meal_assistant, "get_chat_client", lambda settings: fake)
    events = _events(client.post("/api/v1/chat/stream", json={"message": "今晚做什么菜"}))
    done = [item for item in events if item["stage"] == "done"]
    assert len(done) == 1
    assert done[0]["source"] == source
    deltas = [item["text"] for item in events if item["stage"] == "delta"]
    assert deltas == ([done[0]["reply"]] if source == "llm" else [])
    assert all("水煮牛肉" not in str(item) for item in events)
    assert client.get("/api/v1/chat/history").json()[-1]["content"] == done[0]["reply"]


def test_current_time_overrides_saved_limit_but_not_spice(client, dev_user_id, monkeypatch):
    _legacy_preference(client, dev_user_id)
    monkeypatch.setattr(decision, "COOK_DISHES", [
        ("麻婆豆腐", {"stir"}, 20, set()), ("清蒸鲈鱼", {"steam"}, 30, set()),
    ])
    first = client.post("/api/v1/chat", json={"message": "今晚吃什么"}).json()
    assert "暂时没有" in first["reply"]
    second = client.post("/api/v1/chat", json={"message": "今晚做什么菜？最多30分钟"}).json()
    assert second["reply"] == "可以做清蒸鲈鱼，大约 30 分钟。"
    third = client.post("/api/v1/chat", json={"message": "今晚做什么菜"}).json()
    assert "暂时没有" in third["reply"]


@pytest.mark.parametrize("message", ["今晚做什么菜？我就 10 分钟", "我只有10分钟做饭", "十分钟能做完的"])
def test_shorter_turn_budget_does_not_relax_spice_or_persist(client, dev_user_id, monkeypatch, message):
    _legacy_preference(client, dev_user_id)
    monkeypatch.setattr(decision, "COOK_DISHES", [
        ("麻婆豆腐", {"stir"}, 10, set()), ("番茄炒蛋", {"stir"}, 15, set()),
    ])
    data = client.post("/api/v1/chat", json={"message": message}).json()
    assert "暂时没有符合当前条件的菜" in data["reply"]
    assert data["learned"] == []
    after = _events(client.post("/api/v1/chat/stream", json={"message": "今晚晚饭安排一下"}))
    assert after[-1]["reply"] == "可以做番茄炒蛋，大约 15 分钟。"


def test_mixed_preference_and_question_is_answered(client):
    message = "我不吃辣，今晚做什么"
    data = client.post("/api/v1/chat", json={"message": message}).json()
    assert [(item["kind"], item["topic"]) for item in data["learned"]] == [("avoid", "辣")]
    assert data["reply"].startswith("可以做")
    assert client.get("/api/v1/chat/history").json()[-2]["content"] == message


def test_non_recommendation_chat_also_rejects_known_spicy_dish(monkeypatch, fake_settings):
    model = FakeChatClient("加点麻婆豆腐，再用45分钟慢炖。")
    monkeypatch.setattr(meal_assistant, "get_chat_client", lambda settings: model)
    constraints = meal_assistant.ChatConstraints(("辣",), 20)
    message = "豆腐怎么搭配？"
    result = asyncio.run(DietAgent().chat(message, [], constraints=constraints))
    assert result == (DietAgent._fallback(message), [], "fallback")


def test_catalog_and_city_dishes_use_spicy_tags():
    options = dict(decision.ranked_cook_options(30, "", ["辣"]))
    assert "番茄炒蛋" in options
    assert all(minutes <= 30 for minutes in options.values())
    assert options.keys().isdisjoint({"麻婆豆腐", "回锅肉", "鱼香茄子", "蚂蚁上树"})
    places = [{"dish": "商洛搅团", "region": "商洛", "tastes": ("spicy",)}]
    assert nearby.choose(places, {"taste": "any"}, ["辣"], []) is None
    assert nearby.alternatives(places, {"taste": "any"}, ["辣"], []) == []


def test_saved_budget_defaults_recipe_request_and_bounds_cook_decision(client, dev_user_id, monkeypatch):
    _legacy_preference(client, dev_user_id)
    for fields, allowed in [({}, 20), ({"available_minutes": 40}, 40)]:
        res = client.post("/api/v1/recommendations", json={"ingredients": ["鸡蛋", "番茄"], **fields})
        assert res.status_code == 200
        assert all(recipe["prep_minutes"] <= allowed for recipe in res.json()["recipes"])
    monkeypatch.setattr(decision, "COOK_DISHES", [
        ("麻婆豆腐", {"stir"}, 20, set()), ("清蒸鲈鱼", {"steam"}, 30, set()),
        ("番茄炒蛋", {"stir"}, 15, set()),
    ])
    session = client.post("/api/v1/decisions?mode=cook").json()["session_id"]
    for option in ("30", "stir"):
        response = client.post(f"/api/v1/decisions/{session}/answer", params={"option": option})
        assert response.status_code == 200
    assert response.json()["selected_dish"] == "番茄炒蛋"
    assert client.post(f"/api/v1/decisions/{session}/pick", params={"choice": "清蒸鲈鱼"}).status_code == 422
