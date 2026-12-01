"""Actions сайтового pages.yml и примеров 22 §5 закреплены по коммиту (0.3.3).

Полный SHA и `# vX.Y.Z` - как в CI движка; тег можно перевесить, коммит - нет.
"""

from __future__ import annotations

import re
from pathlib import Path

from heron.setup import files
from heron.setup.answers import Answers

ROOT = Path(__file__).resolve().parents[1]
PINNED = re.compile(r"^\s*-? ?uses: [\w.-]+/[\w.-]+@[0-9a-f]{40} # v\d+\.\d+\.\d+$")


def _uses(text: str) -> list[str]:
    return [line for line in text.splitlines() if re.match(r"^\s*-? ?uses: \S+@", line)]


def test_generated_pages_workflow_pins_every_action():
    answers = Answers.model_validate({"publish": {"way": "static", "static_target": "pages"}})
    text = files.pages_yml(answers, "en").text
    uses = _uses(text)
    assert len(uses) == 3, uses
    assert all(PINNED.match(line) for line in uses), uses
    for name in ("actions/checkout@", "actions/upload-pages-artifact@", "actions/deploy-pages@"):
        assert any(name in line for line in uses), name


def test_spec_22_examples_are_pinned_the_same_way():
    for lang in ("ru", "en"):
        text = (ROOT / "docs" / lang / "spec" / "22-deploy.md").read_text("utf-8")
        uses = [line for line in _uses(text) if "actions/" in line]
        assert uses and all(PINNED.match(line) for line in uses), (lang, uses)
    # checkout в примере и в сайтовом workflow - один и тот же коммит
    assert files.PAGES_ACTIONS["checkout"] in text
