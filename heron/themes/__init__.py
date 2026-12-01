"""Темы: встроенная стартовая, каталог HERON, ссылка или свой архив.

Тема с демо-контентом — это архив:

    heron-theme.yaml      имя, название, версия, совместимые версии HERON
    theme/                тема: theme.yaml, шаблоны, модули, стили
    demo/                 демонстрационные страницы темы: content/<язык>/, media/, data/

Откуда берётся:

- **starter** (и «выберу позже») — стартовая тема из самого движка, без сети;
- **по имени** — каталог HERON (`HERON_THEMES_URL`, по умолчанию
  `catalog.json` репозитория тем): имя → адрес архива и его sha256;
- **по ссылке** — архив по https; `#sha256=<хеш>` в конце сверяется;
- **своим архивом** — файл .zip или .tar.gz.

Архив чужой, поэтому распаковка недоверчивая: ни абсолютных путей, ни `..`,
ни ссылок и устройств, предел размера и числа файлов, никакого кода сборки
(`plugins/`, `.py`, `.sh`). После распаковки тема проверяется той же схемой,
что и при сборке, и только потом встаёт на место. Прежняя тема уезжает в
`.heron-cache/setup/`, а не стирается. Демо-контент кладётся только в пустые
места: существующая страница сайта не перезаписывается никогда.

Демо обязательно: `pack` упаковывает тему, только если контент сайта
показывает каждый её тип, блок и вид раздела (`core/demo.py`, E037; у старой
темы без `fields` - предупреждение).

Спецификация: docs/spec/21-engine.md, раздел «heron theme».
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import shutil
import tarfile
import tempfile
import time
import urllib.parse
import urllib.request
import zipfile
import zlib
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

import yaml

from heron.core import paths, yamlsafe
from heron.core.errors import HeronError
from heron.messages import Msg, say

CATALOG_ENV = "HERON_THEMES_URL"
CATALOG_URL = "https://raw.githubusercontent.com/FMSTM/heron-themes/main/catalog.json"
STARTER = "starter"
MANIFEST = "heron-theme.yaml"

MAX_TOTAL = 200 * 1024 * 1024
MAX_FILE = 50 * 1024 * 1024
MAX_FILES = 5000
TIMEOUT = 20
# перенаправления при скачивании: не больше стольких, только https и только эти
# хосты (плюс хост самой ссылки и каталога); свои - через HERON_THEMES_HOSTS
MAX_REDIRECTS = 5
HOSTS_ENV = "HERON_THEMES_HOSTS"
TRUSTED_HOSTS = {
    "github.com",
    "codeload.github.com",
    "raw.githubusercontent.com",
    "objects.githubusercontent.com",
    "release-assets.githubusercontent.com",
}
# записей в архиве всего (с папками): читать заголовки бесконечно не будем
MAX_ENTRIES = 2 * MAX_FILES
FORBIDDEN_PARTS = {"plugins", ".git", "__pycache__"}
FORBIDDEN_SUFFIXES = {".py", ".pyc", ".sh", ".exe", ".bat", ".cmd", ".ps1", ".so", ".dll"}
DEMO_FOLDERS = ("content", "media", "data")
SHA_IN_URL = re.compile(r"#sha256=([0-9a-f]{64})$")
NAME_RE = paths.NAME_RE


@dataclass(slots=True)
class Installed:
    name: str
    created: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    backup: str = ""
    # файлы демо, которые не легли: у сайта уже есть файл по этому пути
    kept: list[str] = field(default_factory=list)


def _fail(message: Msg, hint: Msg | None = None) -> HeronError:
    return HeronError(code="E032", message=message, hint=hint)


_CATALOG: dict[str, list[dict[str, Any]]] = {}


def catalog(timeout: float = 3.0) -> list[dict[str, Any]]:
    """Темы каталога: встроенная всегда, остальные — если каталог доступен.

    Ответ запоминается на время процесса: конфигуратор спрашивает каталог при
    каждом сохранении, и без сети каждое сохранение ждало бы таймаута.
    """
    url = os.environ.get(CATALOG_ENV, CATALOG_URL)
    if url not in _CATALOG:
        _CATALOG[url] = _catalog(url, timeout)
    return list(_CATALOG[url])


def _catalog(url: str, timeout: float) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = [
        {
            "name": STARTER,
            "title": "Starter",
            "description": say("en", "themes_starter_description"),
            "description_ru": say("ru", "themes_starter_description"),
            "builtin": True,
        }
    ]
    if not url.startswith("https://"):
        return out
    request = urllib.request.Request(url, headers={"User-Agent": "heron-theme"})
    try:
        with _opener(url).open(request, timeout=timeout) as response:
            data = json.loads(response.read(2 * 1024 * 1024).decode("utf-8"))
    except Exception:
        return out
    for item in data.get("themes", []) if isinstance(data, dict) else []:
        name = str(item.get("name", "")) if isinstance(item, dict) else ""
        if NAME_RE.match(name) and name != STARTER:
            out.append({k: item.get(k) for k in ("name", "title", "description", "preview")})
    return out


def _entry(name: str) -> dict[str, Any]:
    url = os.environ.get(CATALOG_ENV, CATALOG_URL)
    if not url.startswith("https://"):
        raise _fail(
            Msg("themes_only_https", url=url),
            Msg("themes_catalog_only_https_hint", env=CATALOG_ENV),
        )
    request = urllib.request.Request(url, headers={"User-Agent": "heron-theme"})
    try:
        with _opener(url).open(request, timeout=TIMEOUT) as response:
            data = json.loads(response.read(2 * 1024 * 1024).decode("utf-8"))
    except HeronError:
        raise
    except Exception as error:
        raise _fail(
            Msg("themes_catalog_unreachable", error=error), Msg("themes_catalog_unreachable_hint")
        ) from error
    for item in data.get("themes", []) if isinstance(data, dict) else []:
        if isinstance(item, dict) and item.get("name") == name:
            if not str(item.get("url", "")).startswith("https://"):
                raise _fail(Msg("themes_catalog_no_https", name=name))
            return item
    names = ", ".join(str(i.get("name")) for i in data.get("themes", []) if isinstance(i, dict))
    raise _fail(
        Msg("themes_not_in_catalog", name=name),
        Msg("themes_not_in_catalog_hint", known=f"{STARTER}, {names}".rstrip(", ")),
    )


def _host(url: str) -> str:
    try:
        return (urllib.parse.urlsplit(url).hostname or "").lower()
    except ValueError:
        return ""


def _allowed_hosts(url: str) -> set[str]:
    """Куда можно перенаправить: хост ссылки, хост каталога, GitHub и HERON_THEMES_HOSTS."""
    extra = {h.strip().lower() for h in os.environ.get(HOSTS_ENV, "").split(",") if h.strip()}
    catalog_host = _host(os.environ.get(CATALOG_ENV, CATALOG_URL))
    return {h for h in {_host(url), catalog_host, *TRUSTED_HOSTS, *extra} if h}


class _Redirects(urllib.request.HTTPRedirectHandler):
    """Каждое перенаправление проверяется заново: https, хост из списка, предел числа."""

    max_redirections = MAX_REDIRECTS
    max_repeats = 2

    def __init__(self, allowed: set[str]) -> None:
        super().__init__()
        self.allowed = allowed

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urllib.parse.urljoin(req.full_url, newurl)
        if not target.startswith("https://") or _host(target) not in self.allowed:
            raise _fail(
                Msg("themes_redirect_refused", url=req.full_url, target=target),
                Msg("themes_redirect_refused_hint", env=HOSTS_ENV),
            )
        return super().redirect_request(req, fp, code, msg, headers, target)

    def http_error_302(self, req, fp, code, msg, headers):
        visited = getattr(req, "redirect_dict", {})
        if sum(visited.values()) >= self.max_redirections:
            raise _fail(Msg("themes_too_many_redirects", url=req.full_url, limit=MAX_REDIRECTS))
        return super().http_error_302(req, fp, code, msg, headers)

    http_error_301 = http_error_303 = http_error_307 = http_error_308 = http_error_302


def _opener(url: str) -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(_Redirects(_allowed_hosts(url)))


def _download(url: str) -> bytes:
    if not url.startswith("https://"):
        raise _fail(Msg("themes_only_https", url=url), Msg("themes_only_https_hint"))
    request = urllib.request.Request(url, headers={"User-Agent": "heron-theme"})
    try:
        with _opener(url).open(request, timeout=TIMEOUT) as response:
            if not str(response.geturl()).startswith("https://"):
                raise _fail(Msg("themes_only_https", url=response.geturl()))
            body = response.read(MAX_TOTAL + 1)
    except HeronError:
        raise
    except Exception as error:
        raise _fail(Msg("themes_download_failed", url=url, error=error)) from error
    if len(body) > MAX_TOTAL:
        raise _fail(Msg("themes_url_archive_big", url=url, mb=MAX_TOTAL // (1024 * 1024)))
    return body


def _members(blob: bytes) -> list[tuple[str, bytes]]:
    """Файлы архива (zip или tar.gz) с проверкой каждого пути."""
    files: list[tuple[str, bytes]] = []
    total = 0
    entries = 0

    def count() -> None:
        nonlocal entries
        entries += 1
        if entries > MAX_ENTRIES:
            raise _fail(Msg("themes_archive_limits"))

    def take(name: str, size: int, read) -> None:
        """Проверить путь и прочитать запись не больше пределов, что бы ни писал заголовок."""
        nonlocal total
        path = PurePosixPath(name.replace("\\", "/"))
        leaves = path.is_absolute() or ".." in path.parts or not path.parts
        if leaves or "\x00" in name or re.match(r"^[A-Za-z]:", path.as_posix()):
            raise _fail(Msg("themes_entry_leaves", name=name))
        if any(part in FORBIDDEN_PARTS for part in path.parts):
            raise _fail(Msg("themes_entry_code", name=name))
        if path.suffix.lower() in FORBIDDEN_SUFFIXES:
            raise _fail(Msg("themes_entry_script", name=name))
        if size > MAX_FILE:
            raise _fail(Msg("themes_entry_big", name=name, mb=MAX_FILE // (1024 * 1024)))
        if len(files) >= MAX_FILES or total + size > MAX_TOTAL:
            raise _fail(Msg("themes_archive_limits"))
        # заголовку размера не верим: читаем не больше предела записи и остатка архива
        limit = min(MAX_FILE, MAX_TOTAL - total)
        data = read(limit + 1)
        if len(data) > MAX_FILE:
            raise _fail(Msg("themes_entry_big", name=name, mb=MAX_FILE // (1024 * 1024)))
        if len(data) > limit:
            raise _fail(Msg("themes_archive_limits"))
        total += len(data)
        files.append((path.as_posix(), data))

    def zip_read(archive: zipfile.ZipFile, info: zipfile.ZipInfo):
        def read(limit: int) -> bytes:
            with archive.open(info) as handle:
                return handle.read(limit)

        return read

    try:
        if blob[:4] == b"PK\x03\x04":
            with zipfile.ZipFile(io.BytesIO(blob)) as archive:
                for info in archive.infolist():
                    count()
                    if info.is_dir():
                        continue
                    mode = (info.external_attr >> 16) & 0o170000
                    if mode and mode != 0o100000:
                        raise _fail(Msg("themes_entry_link", name=info.filename))
                    take(info.filename, info.file_size, zip_read(archive, info))
            return files
        try:
            archive = tarfile.open(fileobj=io.BytesIO(blob), mode="r:*")  # noqa: SIM115
        except tarfile.TarError as error:
            raise _fail(Msg("themes_not_archive")) from error
        with archive:
            for member in archive:  # по одной записи, без списка всех заголовков
                count()
                if member.isdir():
                    continue
                if not member.isfile():
                    raise _fail(Msg("themes_entry_link", name=member.name))
                handle = archive.extractfile(member)
                take(
                    member.name,
                    member.size,
                    lambda limit, h=handle: h.read(limit) if h else b"",
                )
    except (
        zipfile.BadZipFile,
        tarfile.TarError,
        EOFError,
        zlib.error,
        OSError,
        ValueError,
    ) as error:
        raise _fail(
            Msg("themes_archive_damaged", kind=type(error).__name__),
            Msg("themes_archive_damaged_hint"),
        ) from error
    return files


def _strip_root(files: list[tuple[str, bytes]]) -> list[tuple[str, bytes]]:
    """Архив, упакованный с общей папкой сверху (`my-theme/theme/...`), — без неё."""
    tops = {name.split("/", 1)[0] for name, _ in files}
    single = len(tops) == 1 and not any(name == MANIFEST for name, _ in files)
    if single and all("/" in name for name, _ in files):
        return [(name.split("/", 1)[1], data) for name, data in files]
    return files


def _no_anchors(name: str, data: bytes) -> None:
    """YAML темы и демо без якорей и ссылок (`heron.core.yamlsafe`) - иначе E032."""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return  # не текст - забота своей проверки
    line = yamlsafe.file_anchor(name, text)
    if line:
        raise _fail(
            Msg("themes_yaml_anchors", file=name, line=line), Msg("loader_yaml_anchors_hint")
        )


def _unpack(blob: bytes, target: Path) -> dict[str, Any]:
    files = _strip_root(_members(blob))
    if not any(name.startswith("theme/") for name, _ in files):
        raise _fail(Msg("themes_no_theme_folder"), Msg("themes_no_theme_folder_hint"))
    # до записи на диск: файл с YAML-бомбой не должен лечь даже во временную папку
    for name, data in files:
        _no_anchors(name, data)
    for name, data in files:
        out = target / name
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(data)
    manifest_path = target / MANIFEST
    manifest: dict[str, Any] = {}
    if manifest_path.is_file():
        loaded = yamlsafe.load(manifest_path.read_text(encoding="utf-8"), theme=True) or {}
        manifest = loaded if isinstance(loaded, dict) else {}
    return manifest


def _check_theme(theme_dir: Path, manifest: dict[str, Any]) -> str:
    """Проверить тему той же схемой, что сборка; вернуть её имя."""
    from heron import __version__
    from heron.contracts.loader import build, read_yaml
    from heron.contracts.theme import ThemeConfig
    from heron.contracts.version import satisfies

    theme_yaml = theme_dir / "theme.yaml"
    if not theme_yaml.is_file():
        raise _fail(Msg("themes_yaml_missing"))
    config = build(ThemeConfig, read_yaml(theme_yaml, theme=True), theme_yaml)
    wanted = str(manifest.get("heron") or "")
    try:
        wanted_ok = not wanted or satisfies(__version__, wanted)
    except ValueError as exc:
        raise _fail(
            exc.args[0]
            if exc.args and isinstance(exc.args[0], Msg)
            else Msg("version_raw", text=str(exc)),
            Msg("version_bad_spec_hint"),
        ) from exc
    if not wanted_ok:
        raise _fail(
            Msg("themes_wants_heron", wanted=wanted, current=__version__),
            Msg("themes_wants_heron_hint"),
        )
    return config.name


def _site_notes(root: Path) -> str:
    """Язык пояснений сайта: --notes команды (`heron theme get --notes ru` или
    `heron theme --notes ru get`), затем HERON_NOTES, затем build.notes из
    site.yaml, иначе en. Порядок тот же, что у сообщений командной строки;
    флаг ищет общая функция `scaffold.ctx_notes`.
    """
    from heron.scaffold import ctx_notes, resolve_notes

    try:
        return resolve_notes(ctx_notes(), root / "site.yaml")
    except ValueError:
        return "en"


def _starter(stage: Path, languages: list[str], notes: str) -> None:
    """Стартовая тема и её демо из самого движка — с комментариями на языке `notes`.

    Комментарии шаблонов и site.css, theme.yaml и комментарии SEO-блока
    демо-страниц — на языке пояснений сайта, как у `heron new` (20 §5).
    """
    from heron.scaffold import starter_theme

    starter_theme(stage, languages, notes)


def _backup_dir(root: Path) -> Path:
    """Свободное имя `.heron-cache/setup/theme.<время>[-N]` — занятое исключительно.

    Две установки в одну секунду иначе получили бы одно имя, и вторая
    копия легла бы поверх первой. Папка создаётся `mkdir` без exist_ok: кто
    создал, тот и владеет именем.
    """
    stamp = time.strftime("%Y%m%d-%H%M%S")
    folder = paths.in_site(root, ".heron-cache/setup")
    folder.mkdir(parents=True, exist_ok=True)
    for number in range(1, 1000):
        rel = f".heron-cache/setup/theme.{stamp}" + (f"-{number}" if number > 1 else "")
        candidate = paths.in_site(root, rel)
        try:
            candidate.mkdir()
        except FileExistsError:
            continue
        return candidate
    raise _fail(Msg("themes_too_many_backups"))


def _place(root: Path, stage: Path, result: Installed) -> None:
    # Куда тема и демо лягут — внутри папки сайта, до первой записи: ссылка
    # theme/, content/ или .heron-cache/ наружу — E024, ничего не меняется.
    theme = paths.in_site(root, "theme")
    paths.in_site(root, ".heron-cache/setup")
    source = stage / "demo"
    demo: list[tuple[Path, Path, str]] = []
    if source.is_dir():
        for folder in DEMO_FOLDERS:
            base = source / folder
            if not base.is_dir():
                continue
            for path in sorted(base.rglob("*")):
                if not path.is_file():
                    continue
                rel = path.relative_to(source).as_posix()
                demo.append((path, paths.in_site(root, rel), rel))

    if theme.exists() or theme.is_symlink():
        backup = _backup_dir(root)
        if theme.is_symlink():
            backup.rmdir()  # ссылка уезжает сама, а не то, на что она ведёт
        try:
            os.rename(theme, backup)
        except OSError:  # другой том: переносом, имя уже занято нами
            backup.rmdir()
            shutil.move(str(theme), str(backup))
        result.backup = backup.relative_to(root).as_posix()
    shutil.copytree(stage / "theme", theme)
    result.created.append("theme/")
    for path, target, rel in demo:
        if target.exists() or target.is_symlink():
            result.kept.append(rel)
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        paths.in_site(root, rel)  # папки созданы — проверить ещё раз
        shutil.copy2(path, target)
        result.created.append(rel)


def _demo_languages(stage: Path, languages: list[str]) -> None:
    """Демонстрационные страницы темы — в каждый язык сайта.

    Они стоят в меню темы, и язык без них давал бы меню в никуда. Нет
    страниц на языке сайта — берутся страницы основного языка, иначе первые.
    Языки демо, которых у сайта нет, не кладутся.
    """
    content = stage / "demo" / "content"
    if not content.is_dir():
        return
    present = sorted(p.name for p in content.iterdir() if p.is_dir())
    if not present:
        return
    base = languages[0] if languages[0] in present else present[0]
    for lang in languages:
        if lang not in present:
            shutil.copytree(content / base, content / lang)
    for lang in present:
        if lang not in languages:
            shutil.rmtree(content / lang)


def install(
    root: Path,
    source: str,
    value: str = "",
    languages: list[str] | None = None,
    upload: Path | None = None,
    *,
    archive: Path | None = None,
    notes: str | None = None,
) -> Installed:
    """Поставить тему в `theme/` сайта; прежнюю — в резервную копию.

    Источник `file`: `upload` (загрузка) и `archive` (доверенный путь из терминала)
    берутся как есть; `value` без них — только путь внутри сайта (E024 иначе).
    `notes` — язык пояснений сайта для стартовой темы; не передан — как у
    командной строки (`_site_notes`). Тема из архива ставится как есть: её
    комментарии пишет автор темы.
    """
    root = Path(root)
    languages = languages or ["en"]
    notes = notes or _site_notes(root)
    with tempfile.TemporaryDirectory(prefix="heron-theme-") as tmp:
        stage = Path(tmp)
        manifest: dict[str, Any] = {}
        if source in ("starter", "later") or (source == "name" and value in ("", STARTER)):
            _starter(stage, languages, notes)
        else:
            if source == "name":
                if not NAME_RE.match(value):
                    raise _fail(Msg("themes_bad_name", value=value))
                entry = _entry(value)
                blob = _download(str(entry["url"]))
                expected = str(entry.get("sha256") or "")
            elif source == "url":
                match = SHA_IN_URL.search(value)
                expected = match.group(1) if match else ""
                blob = _download(SHA_IN_URL.sub("", value))
            elif source == "file":
                path = upload or archive
                if path is None:
                    if value.strip().startswith(("/", "\\")) or Path(value).is_absolute():
                        raise HeronError(
                            code="E024",
                            message=Msg("themes_path_outside", value=value),
                            path="answers.theme.value",
                            hint=Msg("themes_path_outside_hint"),
                        )
                    path = paths.source(root, value, where="answers.theme.value")
                if not path.is_file():
                    raise _fail(Msg("themes_no_archive", value=value))
                if path.stat().st_size > MAX_TOTAL:
                    raise _fail(Msg("themes_archive_too_large"))
                blob = path.read_bytes()
                expected = ""
            else:
                raise _fail(Msg("themes_unknown_source", source=source))
            if expected:
                actual = hashlib.sha256(blob).hexdigest()
                if actual != expected:
                    raise _fail(
                        Msg("themes_checksum"),
                        Msg("themes_checksum_hint", expected=expected, actual=actual),
                    )
            manifest = _unpack(blob, stage)
        _demo_languages(stage, languages)
        name = _check_theme(stage / "theme", manifest)
        result = Installed(name=name)
        _place(root, stage, result)
        return result


def check_demo(root: Path) -> list[Msg]:
    """Контент сайта - полное демо темы `theme/`: иначе HeronError (E037 или ошибка контента).

    Возвращает предупреждения: у старой темы без `fields` неполное демо - не отказ.
    """
    from heron.contracts.site import load_site
    from heron.contracts.theme import load_theme
    from heron.core import build as pipeline
    from heron.core import demo
    from heron.core import resolver as found_theme
    from heron.core.errors import Collector
    from heron.core.hooks import Hooks

    root = Path(root).resolve()
    if not (root / "site.yaml").is_file():
        raise HeronError(
            code=demo.CODE,
            message=Msg("demo_no_site", path=str(root)),
            path=str(root / "site.yaml"),
            hint=Msg("demo_no_site_hint"),
        )
    collector = Collector()
    config = load_site(root / "site.yaml")
    theme_dir = root / "theme"
    theme = load_theme(theme_dir / "theme.yaml")
    hooks = Hooks()
    found_theme.plugins(root, config.plugins, hooks)
    site = pipeline.content(root, config, theme, theme_dir, hooks, collector, False)
    if not collector.errors:
        demo.verify(theme, theme_dir, site, config, collector, hooks)
    if collector.errors:
        raise collector.errors[0]
    return [
        warning.message
        for warning in collector.warnings
        if getattr(warning.message, "key", None) == "demo_incomplete_old"
    ]


def pack(root: Path, out: Path, notices: list[Msg] | None = None) -> Path:
    """Упаковать тему сайта и его контент (демонстрационные страницы темы) в архив темы.

    Сначала - проверка демо (`check_demo`): тема, у которой демо показывает не
    всё, не упаковывается. Предупреждения проверки - в `notices`.
    """
    root = Path(root)
    theme = root / "theme"
    packed = [theme] + [root / folder for folder in DEMO_FOLDERS]
    for base in packed:
        for path in sorted(base.rglob("*")) if base.is_dir() else []:
            if path.is_file() and path.suffix.lower() in (".yaml", ".yml", ".md"):
                _no_anchors(path.relative_to(root).as_posix(), path.read_bytes())
    name = _check_theme(theme, {})
    warned = check_demo(root)
    if notices is not None:
        notices.extend(warned)
    from heron import __version__

    major, minor, *_ = __version__.split(".")
    manifest = {
        "name": name,
        "heron": f">={major}.{minor},<{major}.{int(minor) + 1}",
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(out, "w:gz") as archive:
        data = yaml.safe_dump(manifest, allow_unicode=True).encode("utf-8")
        info = tarfile.TarInfo(MANIFEST)
        info.size = len(data)
        archive.addfile(info, io.BytesIO(data))
        for path in sorted(theme.rglob("*")):
            if path.is_file():
                archive.add(path, arcname=f"theme/{path.relative_to(theme).as_posix()}")
        for folder in DEMO_FOLDERS:
            base = root / folder
            for path in sorted(base.rglob("*")) if base.is_dir() else []:
                if path.is_file() and path.name not in ("heron-readme.md", ".gitkeep"):
                    archive.add(path, arcname=f"demo/{path.relative_to(root).as_posix()}")
    return out
