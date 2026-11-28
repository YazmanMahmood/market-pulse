"""Logging setup with a redaction filter.

Financial figures, tokens and passwords must never reach a log line. The
filter is a backstop, not a licence to log secrets: the rule is still to not
pass them to the logger in the first place.
"""

from __future__ import annotations

import logging
import re
import sys

_REDACTION = "[redacted]"

# Scheme-prefixed and self-identifying secrets are scrubbed first. Running the
# key/value rule alone over `Authorization: Bearer <token>` would consume only
# the word "Bearer" and leave the token itself sitting in the line.
_BEARER = re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._\-]+")
_JWT = re.compile(r"\beyJ[A-Za-z0-9._\-]{10,}")

# key=value and "key": "value", quoted or bare. The key is preserved so the
# line still records what was withheld.
_KEY_VALUE = re.compile(
    r"""(?ix)
    (?P<key>["']?\b(?:password|passwd|secret|token|api[_-]?key|authorization)\b["']?)
    (?P<sep>\s*[=:]\s*)
    (?P<value>"[^"]*"|'[^']*'|[^\s,;)\]}]+)
    """
)


class RedactionFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = self.scrub(record.msg)
        if record.args:
            if isinstance(record.args, dict):
                record.args = {k: self._scrub_value(v) for k, v in record.args.items()}
            else:
                record.args = tuple(self._scrub_value(a) for a in record.args)
        return True

    @staticmethod
    def scrub(text: str) -> str:
        text = _BEARER.sub(_REDACTION, text)
        text = _JWT.sub(_REDACTION, text)
        return _KEY_VALUE.sub(rf"\g<key>\g<sep>{_REDACTION}", text)

    @classmethod
    def _scrub_value(cls, value: object) -> object:
        return cls.scrub(value) if isinstance(value, str) else value


def configure_logging(level: str = "INFO") -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(name)s %(message)s"))
    handler.addFilter(RedactionFilter())

    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(level.upper())

    # SQLAlchemy echoes bound parameters at INFO, which would include
    # encrypted payloads and password hashes.
    logging.getLogger("sqlalchemy.engine").setLevel(logging.WARNING)
