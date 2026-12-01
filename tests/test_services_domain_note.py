"""Сведение про домен сборки в кабинете HERON - одно правило для скрипта и чата (0.3.3).

Хаб отвечает только адресам из кабинета (Origin страницы). Для каждой сборки, где
`services.heron` или `services.chat` действительно включён, - сведение с доменом
именно этой сборки; у дева особого статуса нет. Не предупреждение: `--strict`
его не считает.
"""

from __future__ import annotations

import pytest

from heron.contracts.site import SiteConfig
from heron.core.errors import Collector
from heron.modules import services

SITE = "hs_01JDX8Q7M2K9V4T6R3N5P8W1ZC"
CHAT = "hcw_DTTQXXFWX2X8F6XHB1RQXBRN8G"
BASE = {
    "heron": ">=0.3,<0.4",
    "site": {
        "domain": "site.example",
        "domains": {"dev": "dev.site.example"},
        "theme": "main",
        "default_lang": "en",
        "languages": ["en"],
    },
}


def _notes(block: dict, env: str) -> list[tuple[str, dict]]:
    config = SiteConfig.model_validate({**BASE, "services": block})
    collector = Collector()
    services.domain_notes(config, env, collector)
    assert collector.warnings == [] and collector.errors == []
    return [(n.message.key, n.message.fields) for n in collector.notes]


@pytest.mark.parametrize(
    ("block", "key"),
    [
        ({"heron": SITE}, "services_domain_heron"),
        ({"chat": {"widget": CHAT}}, "services_domain_chat"),
    ],
)
@pytest.mark.parametrize(("env", "domain"), [("dev", "dev.site.example"), ("prod", "site.example")])
def test_every_enabled_build_names_its_own_domain(block, key, env, domain):
    assert _notes(block, env) == [(key, {"env": env, "domain": domain})]


def test_domain_falls_back_to_the_base_host():
    assert _notes({"heron": SITE}, "stage") == [
        ("services_domain_heron", {"env": "stage", "domain": "site.example"})
    ]


def test_no_note_where_the_service_is_not_active():
    assert _notes({"heron": {"site": SITE, "env": ["prod"]}}, "dev") == []
    assert _notes({"heron": {"site": ""}}, "prod") == []  # пустой номер - выключен
    assert _notes({"chat": {"widget": ""}}, "prod") == []
    assert _notes({}, "prod") == []


def test_heron_over_chat_gives_one_note_for_the_script():
    notes = _notes({"heron": SITE, "chat": {"widget": CHAT}}, "prod")
    assert [key for key, _ in notes] == ["services_domain_heron"]


def test_message_text_names_the_domain():
    from heron.messages import Msg

    text = Msg("services_domain_heron", env="dev", domain="dev.site.example").text("ru")
    assert text.startswith("HERON: сайт dev.site.example") and "кабинете HERON" in text
    en = Msg("services_domain_chat", env="prod", domain="site.example").text("en")
    assert "site.example" in en and "allowed addresses" in en
