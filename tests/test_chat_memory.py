import pytest

from core.chat_memory import ChatMemory, chat_id, chat_name
from core.config import AppConfig, AppRule, Layout, RuleMode
from core.layout_manager import WindowInfo
from core.switcher_service import SwitcherService
from tests.test_switcher_service import FakeBackend

EN, RU, UA = Layout.EN, Layout.RU, Layout.UA


def chat(title, window_id=5):
    return WindowInfo("Telegram.exe", window_id, title=title)


@pytest.mark.parametrize(
    "title",
    [
        "Анна",
        "(3) Анна",
        "(3) Анна \u2013 (12)",
        "Анна \u2013 (1)",
        "\u2068Анна\u2069 \u2013 (7)",
    ],
)
def test_counters_do_not_change_the_chat(title):
    assert chat_name(title) == "Анна"


def test_account_is_kept_without_counter():
    assert chat_name("(2) Анна @ Work (15)") == "Анна @ Work"


def test_digits_that_belong_to_the_name_are_kept():
    assert chat_name("Группа (2)") == "Группа (2)"


def make(tmp_path, **settings):
    backend = FakeBackend()
    backend.window = chat("Анна")
    settings.setdefault("new_windows_english", False)
    service = SwitcherService(backend, AppConfig(**settings), sleep=lambda _: None,
                              chats=ChatMemory(tmp_path / "chats.json"))
    return service, backend


def visit(service, backend, window, user_picks=None):
    backend.window = window
    for _ in range(8):  # long enough to settle
        service.poll()
    if user_picks:
        backend.layout = user_picks
        service.poll()
    return backend.layout


def test_new_chat_gets_the_default_and_each_chat_is_remembered(tmp_path):
    service, backend = make(tmp_path)
    backend.layout = EN
    assert visit(service, backend, chat("Анна")) is RU
    visit(service, backend, chat("Анна"), user_picks=UA)
    assert visit(service, backend, chat("Борис")) is RU
    visit(service, backend, chat("Борис"), user_picks=EN)
    assert visit(service, backend, chat("(4) Анна \u2013 (4)")) is UA
    assert visit(service, backend, chat("Борис")) is EN


def test_chats_survive_a_restart_without_storing_names(tmp_path):
    service, backend = make(tmp_path)
    visit(service, backend, chat("Анна"), user_picks=UA)
    stored = (tmp_path / "chats.json").read_text(encoding="utf-8")
    assert "Анна" not in stored and chat_id("telegram.exe", "Анна") in stored
    service, backend = make(tmp_path)
    assert visit(service, backend, chat("Анна", window_id=99)) is UA


def test_manual_switch_soon_after_opening_a_chat_is_kept(tmp_path):
    service, backend = make(tmp_path)
    visit(service, backend, chat("Анна"))
    backend.window = chat("Борис")
    service.poll()
    service.poll()
    service.poll()
    backend.layout = UA
    service.poll()
    assert backend.layout is UA


def test_fixed_rule_beats_chat_memory(tmp_path):
    rule = AppRule(process="Telegram.exe", mode=RuleMode.FIXED, layout=RU)
    service, backend = make(tmp_path, rules=[rule])
    assert visit(service, backend, chat("Анна")) is RU
    assert not (tmp_path / "chats.json").exists()


def test_other_programs_ignore_titles(tmp_path):
    service, backend = make(tmp_path)
    backend.layout = RU
    assert visit(service, backend, WindowInfo("notepad.exe", 1, title="a.txt")) is RU
    visit(service, backend, WindowInfo("notepad.exe", 1, title="b.txt"), user_picks=UA)
    assert not (tmp_path / "chats.json").exists()


@pytest.mark.parametrize("content", ["not json", "[]", '{"chats": {"x": "FR"}}'])
def test_broken_memory_file_starts_empty(tmp_path, content):
    path = tmp_path / "chats.json"
    path.write_text(content, encoding="utf-8")
    assert ChatMemory(path).get("x") is None


def test_title_is_not_in_the_repr():
    assert "Анна" not in repr(chat("Анна"))


@pytest.mark.parametrize("english,expected", [(True, EN), (False, RU)])
def test_new_window_switch(tmp_path, english, expected):
    service, backend = make(tmp_path, new_windows_english=english)
    backend.layout = RU
    assert visit(service, backend, WindowInfo("notepad.exe", 1)) is expected


def test_known_window_keeps_its_layout_with_english_for_new_ones(tmp_path):
    service, backend = make(tmp_path, new_windows_english=True)
    first, second = WindowInfo("notepad.exe", 1), WindowInfo("mail.exe", 2)
    visit(service, backend, first, user_picks=UA)
    assert visit(service, backend, second) is EN
    assert visit(service, backend, first) is UA
