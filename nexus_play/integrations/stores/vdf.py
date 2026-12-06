"""Leitor do formato de texto KeyValues (VDF/ACF) usado pela Steam."""

from __future__ import annotations

import re

_TOKEN = re.compile(r'"((?:[^"\\]|\\.)*)"|([{}])|(//[^\n]*)')
_ESCAPES = {"\\\\": "\\", '\\"': '"', "\\n": "\n", "\\t": "\t"}


class VdfError(ValueError):
    pass


def _unescape(text: str) -> str:
    return re.sub(r'\\[\\"nt]', lambda m: _ESCAPES[m.group(0)], text)


def loads(text: str) -> dict:
    """Converte VDF em dicionários aninhados (chaves repetidas: vale a última)."""
    root: dict = {}
    stack = [root]
    key: str | None = None
    for match in _TOKEN.finditer(text):
        quoted, brace, comment = match.groups()
        if comment is not None:
            continue
        if brace == "{":
            if key is None:
                raise VdfError("Bloco sem nome.")
            child: dict = {}
            stack[-1][key] = child
            stack.append(child)
            key = None
        elif brace == "}":
            if len(stack) == 1:
                raise VdfError("Chave de fechamento sobrando.")
            stack.pop()
            key = None
        elif key is None:
            key = _unescape(quoted)
        else:
            stack[-1][key] = _unescape(quoted)
            key = None
    if len(stack) != 1:
        raise VdfError("Arquivo incompleto.")
    return root


def find(data: dict, key: str) -> dict | str | None:
    """Busca uma chave no primeiro nível ignorando maiúsculas/minúsculas."""
    lowered = key.casefold()
    for k, v in data.items():
        if k.casefold() == lowered:
            return v
    return None
