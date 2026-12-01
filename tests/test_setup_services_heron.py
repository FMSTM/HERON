"""Конфигуратор: `services.heron` - номер сайта, хаб, окружения (0.3.3).

- номер проверяется тем же `SITE_KEY`, хаб - только https origin;
- короткая запись остаётся строкой, с хабом или окружениями пишется блок;
- пустой номер - скрипт выключен, блок остаётся, сборка зелёная;
- `services.chat` и прочие окружения при сохранении не теряются;
- при включённом `heron` чат идёт через хаб: страница говорит об этом.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from heron.contracts.site import SiteConfig
from heron.core.errors import Collector
from heron.modules import services
from heron.setup import answers as setup_answers

SITE = "hs_01JDX8Q7M2K9V4T6R3N5P8W1ZC"
CHAT = "hcw_DTTQXXFWX2X8F6XHB1RQXBRN8G"
DEV_HUB = "https://dev-hub.heron.software"
SPEC = ">=0.3,<0.4"
BASE = {
    "heron": SPEC,
    "site": {"domain": "site.example", "theme": "main", "default_lang": "en", "languages": ["en"]},
}
PAGE = Path(services.__file__).resolve().parents[1] / "setup" / "page.js"


def _save(data: dict, heron: dict | None = None, **more) -> dict:
    """Сохранение студии: прочитать ответы, поправить группу heron, записать."""
    answers = setup_answers.read(data)
    if heron is not None:
        answers.heron = setup_answers.HeronAnswers.model_validate(heron)
    for key, value in more.items():
        setattr(answers, key, value)
    return setup_answers.merge(data, answers, SPEC)


def _errors(data: dict) -> list:
    collector = Collector()
    services.verify(SiteConfig.model_validate(data), collector)
    return collector.errors


def test_round_trip_short_form_and_block():
    out = _save(dict(BASE), {"site": SITE})
    assert out["services"] == {"heron": SITE}  # только номер - короткая запись
    assert setup_answers.read(out).heron.site == SITE
    assert _save(out)["services"] == {"heron": SITE}  # пересохранение ничего не меняет

    block = _save(out, {"site": SITE, "hub": DEV_HUB + "/", "envs": ["dev"]})
    assert block["services"] == {"heron": {"site": SITE, "hub": DEV_HUB, "env": ["dev"]}}
    back = setup_answers.read(block).heron
    assert (back.site, back.hub, back.envs) == (SITE, DEV_HUB, ["dev"])
    assert _errors(block) == []
    config = SiteConfig.model_validate(block)
    assert services.active(config, "dev") and services.active(config, "prod") == []


@pytest.mark.parametrize(
    "heron",
    [
        {"site": "hs_short"},
        {"site": "hcw_DTTQXXFWX2X8F6XHB1RQXBRN8G"},  # ключ чата - не номер сайта
        {"site": "hs_01JDX8Q7M2K9V4T6R3N5P8W1ZI"},  # I не из алфавита Crockford
        {"site": SITE, "hub": "http://hub.example"},
        {"site": SITE, "hub": "https://hub.example/path"},
        {"site": SITE, "envs": ["Dev"]},
    ],
)
def test_rejects_bad_values(heron):
    with pytest.raises(ValueError):
        setup_answers.Answers.model_validate({"heron": heron})


def test_clearing_keeps_the_block_and_turns_it_off():
    data = {**BASE, "services": {"heron": {"site": SITE, "hub": DEV_HUB, "env": ["dev"]}}}
    out = _save(data, {"site": "", "hub": DEV_HUB, "envs": ["dev"]})
    assert out["services"] == {"heron": {"hub": DEV_HUB, "env": ["dev"]}}
    assert _errors(out) == []
    config = SiteConfig.model_validate(out)
    assert services.active(config, "dev") == []
    collector = Collector()
    services.key_notes(config, "dev", collector)
    assert [n.message.key for n in collector.notes] == ["services_heron_no_key"]

    # короткую запись стёрли - блок остаётся пустым, сборка зелёная
    short = _save({**BASE, "services": {"heron": SITE}}, {"site": ""})
    assert short["services"] == {"heron": {}}
    assert _errors(short) == []
    assert services.active(SiteConfig.model_validate(short), "prod") == []
    # не было и номера нет - блок не заводится
    assert "services" not in _save(dict(BASE))


def test_coexists_with_chat_and_keeps_other_envs():
    data = {
        **BASE,
        "services": {
            "chat": {"widget": CHAT, "env": ["dev"]},
            "heron": {"site": SITE, "env": {"stage": None, "prod": {"hub": DEV_HUB}}},
        },
    }
    answers = setup_answers.read(data)
    assert set(answers.heron.envs) == {"stage", "prod"}
    assert answers.chat.widget == CHAT
    out = _save(data)
    assert out["services"]["chat"] == {"widget": CHAT, "env": ["dev"]}
    assert out["services"]["heron"]["env"] == {"stage": None, "prod": {"hub": DEV_HUB}}
    # dev включили - добавился, stage и свои значения prod на месте
    on = _save(out, {"site": SITE, "envs": ["dev", "prod", "stage"]})
    assert on["services"]["heron"]["env"] == {"stage": None, "prod": {"hub": DEV_HUB}, "dev": None}
    # новый номер рядом с чатом: оба блока, в общей сборке главнее heron
    both = _save({**BASE, "services": {"chat": {"widget": CHAT}}}, {"site": SITE})
    assert both["services"] == {"chat": {"widget": CHAT}, "heron": SITE}
    config = SiteConfig.model_validate(both)
    assert [s.name for s in services.active(config, "prod")] == ["heron"]


def test_page_has_the_field_and_the_chat_note():
    text = PAGE.read_text("utf-8")
    assert 'checked("heron.site", SITE_KEY' in text
    assert "const SITE_KEY = /^hs_[0-9A-HJKMNP-TV-Z]{26}$/;" in text
    assert services.SITE_KEY.pattern.replace("\\Z", "$") in text
    for key in ("heron_key", "heron_key_bad", "heron_hub", "heron_over_chat"):
        assert text.count(key + ":") == 2, key  # ru и en
