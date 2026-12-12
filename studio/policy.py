"""Portable artifact names and conservative disclosure defaults.

This is a guardrail for an explicit selection. It cannot classify arbitrary
binary formats or decide whether data is approved for publication.
"""
from functools import lru_cache, partial
import re
import unicodedata

MAX_FILE = 512 * 1024 * 1024
MAX_TOTAL = 1024 * 1024 * 1024
MAX_ITEMS = 256
CACHE = frozenset({
    "node_modules", "__pycache__", ".venv", "venv", ".pytest_cache", ".mypy_cache",
    ".ruff_cache", ".gradle", ".cache", ".tox", ".pnpm-store", ".next", ".turbo",
})
_FORBIDDEN = frozenset({
    ".ssh", ".gnupg", ".aws", ".azure", ".kube", ".docker", ".config", ".npmrc",
    ".pypirc", ".netrc", "_netrc", ".git-credentials", ".gitconfig", ".hg",
    ".svn", ".gpg", ".bash_history", ".zsh_history", ".python_history", ".curlrc",
    ".authinfo", ".htpasswd", ".pgpass", ".my.cnf", ".yarnrc", ".yarnrc.yml",
    "known_hosts", "authorized_keys", "passwd", "shadow", ".codex", ".claude",
    ".opencode", ".vscode", ".idea", "auth.json", "keychain", "cookies", "login data", ".dockercfg", ".s3cfg", ".boto", ".gitcookies", "authinfo", "netrc", "kubeconfig", "keychains",
})
_BACKUPS = (".netrc", "_netrc", ".npmrc", ".pypirc", ".git-credentials", ".pgpass",
            ".my.cnf", ".htpasswd", ".yarnrc", ".authinfo", "auth.json", "id_rsa", "id_ed25519", "id_dsa", "id_ecdsa")
_BACKUP_NAMES = tuple(p + suffix for p in _BACKUPS for suffix in (".", "~", "-", "_"))
_INSTRUCTIONS = frozenset({
    "agents.md", "agents.override.md", "claude.md", "gemini.md", ".worktreeinclude",
    ".gitattributes", ".gitmodules", ".gitignore", ".github", "opencode.json", "opencode.jsonc",
    ".ds_store", ".git",
})
_SENSITIVE = re.compile(
    r"(^|[. _-])(env(rc)?|secrets?|credentials?|auth|passwords?|passwd|tokens?|cookies?|"
    r"private[ _-]?key|api[ _-]?key|access[ _-]?key|service[ _-]?account|oauth|sessions?|"
    r"id_(rsa|dsa|ecdsa|ed25519)|keystore|kubeconfig|keychain|vault)([. _-]|$)"
    r"|\.(pem|p12|pfx|jks|kdbx?|ppk|asc|gpg|key|crt|cer|der|ovpn|mobileprovision|keychain-db)(?:$|[.~_-])"
)
_DEVICE = re.compile(r"(?:con|prn|aux|nul|conin\$|conout\$|(?:com|lpt)[0-9]) *(?:\..*)?$")
_BAD = re.compile(r'[<>:"\\|?*\x00-\x1f\x7f]')


def portable_key(path):
    return unicodedata.normalize("NFKC", path).casefold()


def _segment_reason(segment):
    # _BAD already covers all ASCII control characters.
    part = portable_key(segment)
    if (not part or part in (".", "..") or part.endswith((" ", ".")) or "/" in part
            or part.startswith(" ") or _BAD.search(part) or _DEVICE.fullmatch(part)
            or (not segment.isascii() and any(unicodedata.category(c) in
                                              ("Cc", "Cf", "Cs", "Zl", "Zp") for c in segment))
            or len(segment.encode("utf8", "replace")) > 255):
        return "unsafe"
    if (part in _FORBIDDEN or _SENSITIVE.search(part) or part.startswith(".env")
            or part.startswith(_BACKUP_NAMES)
            or _SECRET.search(segment.encode("utf-8", "replace"))):
        return "sensitive"
    if part in _INSTRUCTIONS or part.startswith(".git") or part.startswith("._"):
        return "policy"
    if part in CACHE:
        return "cache"
    return None


def _path_reason(path, check):
    if type(path) is not str or not path or len(path.encode("utf8", "replace")) > 1024:
        return "unsafe"
    segments = path.split("/")
    if len(segments) > 64:
        return "unsafe"
    for segment in segments:
        reason = check(segment)
        if reason:
            return reason
    return None


def blocked_path(path):
    """Check the full relative name and each ancestor before any open."""
    return _path_reason(path, _segment_reason)


def inventory_checker():
    """Reuse common components for one inventory only. Never cache filesystem state."""
    return partial(_path_reason, check=lru_cache(maxsize=128)(_segment_reason))


# Common high-confidence credential shapes. Always inspect a rolling overlap,
# so a match cannot hide at a read boundary. Do not log matching content.
_SECRET = re.compile(
    rb"-----BEGIN (?:[A-Z0-9 ]{0,32})PRIVATE KEY-----"
    rb"|(?:AKIA|ASIA)[0-9A-Z]{16}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[a-zA-Z0-9_]{20,}"
    rb"|sk-(?:proj-)?[A-Za-z0-9_-]{20,}|xox[baprs]-[A-Za-z0-9-]{10,}"
    rb"|(?i:(?:\b|_)(?:api[ _-]?key|access[ _-]?token|refresh[ _-]?token|client[ _-]?secret|"
    rb"secret(?:[ _-]?key)?|password|passwd|auth[ _-]?token|token|authorization)\b"
    rb"[\"']?[ \t]{0,16}[:=][ \t]{0,16}[\"']?[^\s\"'{}\[\],]{3,}|"
    rb"\bbearer[ \t]{1,8}[\w._~-]{8,}|\b[a-z]{2,9}://[^\s/:@]{1,64}:[^\s/@]{1,96}@)"
)


# Every branch of _SECRET contains at least one of these literal fragments.
# In ordinary binary output, native bytes searches can dismiss most blocks
# without running a regex across every byte. Boundary tests cover all branches.
_SEEDS = (b"key", b"akia", b"asia", b"ghp_", b"gho_", b"ghu_", b"ghs_", b"ghr_",
          b"github_pat_", b"sk-", b"xox", b"token", b"secret", b"passw",
          b"authorization", b"bearer", b"://")
_WINDOW = 16 * 1024
OVERLAP = 512


def guard_content(data):
    for start in range(0, len(data), _WINDOW):
        part = data[max(start - OVERLAP, 0):start + _WINDOW]
        if len(part) >= 2048:
            normalized = part.lower()
            if not any(marker in normalized for marker in _SEEDS):
                continue
        if _SECRET.search(part):
            from .errors import SensitiveContent
            raise SensitiveContent("Possible credential detected. Remove this item and review the original locally.")
