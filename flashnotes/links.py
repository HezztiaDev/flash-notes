"""Detección y resolución de enlaces Markdown y URLs en líneas de texto."""

from dataclasses import dataclass
import re

# Enlaces Markdown: [texto](url) permitiendo un nivel de paréntesis balanceados en la URL
_MARKDOWN_LINK_RE = re.compile(
    r"\[([^\]]+)\]\(((?:https?://|www\.)(?:[^\s()]+|\([^\s()]*\))+)\)"
)

# URLs sueltas en texto plano
_BARE_URL_RE = re.compile(r"(?:https?://|www\.)[^\s<>\"'`\]]+")

_TRAILING_PUNCTUATION = ".,;:!?'\"`]"


@dataclass(frozen=True, slots=True)
class LinkMatch:
    """Representa un enlace detectado dentro de una línea."""

    start: int
    end: int
    url: str


def _normalize_url(raw_url: str) -> str:
    """Normaliza una URL agregando https:// si comienza con www."""
    if raw_url.startswith("www."):
        return f"https://{raw_url}"
    return raw_url


def _trim_bare_url(raw_url: str) -> str:
    """Elimina puntuación final que no forma parte de la URL."""
    url = raw_url
    while url:
        last = url[-1]
        if last in _TRAILING_PUNCTUATION:
            url = url[:-1]
            continue
        if last == ")" and url.count(")") > url.count("("):
            url = url[:-1]
            continue
        break
    return url


def find_links_in_line(line: str) -> list[LinkMatch]:
    """Devuelve todos los enlaces (Markdown y URLs sueltas) ordenados por posición."""
    if "http" not in line and "www." not in line:
        return []

    matches: list[LinkMatch] = []
    occupied: list[tuple[int, int]] = []

    for md_match in _MARKDOWN_LINK_RE.finditer(line):
        start, end = md_match.span()
        url = _normalize_url(md_match.group(2))
        matches.append(LinkMatch(start=start, end=end, url=url))
        occupied.append((start, end))

    for url_match in _BARE_URL_RE.finditer(line):
        start, end = url_match.span()
        # Evita duplicar URLs que ya pertenecen a un enlace Markdown
        if any(occ_start <= start < occ_end for occ_start, occ_end in occupied):
            continue
        trimmed = _trim_bare_url(url_match.group(0))
        if not trimmed:
            continue
        matches.append(
            LinkMatch(
                start=start,
                end=start + len(trimmed),
                url=_normalize_url(trimmed),
            )
        )

    matches.sort(key=lambda item: item.start)
    return matches


def find_link_at(line: str, col: int, *, inclusive_end: bool = False) -> LinkMatch | None:
    """Busca un enlace que contenga la columna indicada dentro de la línea."""
    for match in find_links_in_line(line):
        if inclusive_end:
            if match.start <= col <= match.end:
                return match
        elif match.start <= col < match.end:
            return match
    return None
