import pytest

from core.chat_memory import TAB_LIMIT, ChatMemory, is_new_tab, page_name
from core.config import AppConfig, Layout
from core.layout_manager import WindowInfo
from core.switcher_service import SwitcherService
from tests.test_chat_memory import visit
from tests.test_switcher_service import FakeBackend

EN, RU, UA = Layout.EN, Layout.RU, Layout.UA


def tab(title, window_id=7):
    return WindowInfo("chrome.exe", window_id, title=f"{title} - Google Chrome")


def make(tmp_path):
    backend = FakeBackend()
    service = SwitcherService(backend, AppConfig(), sleep=lambda _: None,
                              tabs=ChatMemory(tmp_path / "tabs.json", TAB_LIMIT))
    return service, backend


@pytest.mark.parametrize("title", [
    "YouTube - Google Chrome",
    "(3) YouTube - Google Chrome",
    "YouTube — Mozilla Firefox",
    "● YouTube — Mozilla Firefox Private Browsing",
])
def test_page_name(title):
    assert page_name(title) == "YouTube"


@pytest.mark.parametrize("title", [
    "Новая вкладка - Google Chrome",
    "New Tab - Google Chrome",
    "Mozilla Firefox",
])
def test_new_tab(title):
    assert is_new_tab(title)


def test_browser_starts_in_english_and_tabs_are_remembered(tmp_path):
    service, backend = make(tmp_path)
    backend.layout = RU
    assert visit(service, backend, tab("Claude")) is EN
    visit(service, backend, tab("Claude"), user_picks=RU)
    assert visit(service, backend, tab("Новая вкладка")) is EN
    visit(service, backend, tab("Переводчик"), user_picks=UA)
    assert visit(service, backend, tab("Claude")) is RU
    assert visit(service, backend, tab("Переводчик")) is UA


def test_unknown_page_in_the_same_window_keeps_the_layout(tmp_path):
    service, backend = make(tmp_path)
    visit(service, backend, tab("Claude"), user_picks=RU)
    assert visit(service, backend, tab("Разбор PDF - Claude")) is RU


def test_new_tab_does_not_remember(tmp_path):
    service, backend = make(tmp_path)
    visit(service, backend, tab("Новая вкладка"), user_picks=RU)
    visit(service, backend, tab("Поиск"))
    assert visit(service, backend, tab("Новая вкладка")) is EN


def test_title_changed_in_background_restores_the_window_layout(tmp_path):
    service, backend = make(tmp_path)
    visit(service, backend, tab("Claude"), user_picks=RU)
    visit(service, backend, WindowInfo("notepad.exe", 1), user_picks=UA)
    assert visit(service, backend, tab("Ответ готов - Claude")) is RU


def test_switch_carries_over_a_title_change(tmp_path):
    service, backend = make(tmp_path)
    backend.layout = RU
    backend.window = tab("claude.ai")
    accept = backend.set_layout
    backend.set_layout = lambda layout: True  # the window drops the first request
    service.poll()
    backend.set_layout = accept
    assert visit(service, backend, tab("Claude")) is EN


def test_tabs_survive_a_restart(tmp_path):
    service, backend = make(tmp_path)
    visit(service, backend, tab("Claude"), user_picks=RU)
    service, backend = make(tmp_path)
    assert visit(service, backend, tab("Claude", window_id=99)) is RU


def test_recently_used_pages_are_kept(tmp_path):
    memory = ChatMemory(limit=2)
    memory.set("a", RU)
    memory.set("b", RU)
    memory.set("a", RU)
    memory.set("c", RU)
    assert memory.get("a") is RU and memory.get("b") is None
