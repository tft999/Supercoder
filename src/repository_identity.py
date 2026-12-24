"""Normalize Git addresses without retaining login details or local filesystem paths."""

import re
from urllib.parse import urlsplit


def canonical(value):
    value = value.strip()
    if not value:
        return ""
    bad = ValueError("请填写 Git 仓库地址，如 git.example.com/team/payment")
    if re.match(r"^[a-zA-Z]:[/\\]", value):
        raise bad
    if any(x in value for x in ("\\", "?", "#")) or len(value) > 500:
        raise bad
    if "://" not in value:
        match = re.fullmatch(r"(?:[^/@:]+@)?([^/:]+):([^/].*)", value)
        if match and not match[2].split("/")[0].isdigit():
            value = match[1] + "/" + match[2]
        value = "ssh://" + value
    u = urlsplit(value)
    if (
        u.scheme not in ("ssh", "https", "http", "git")
        or not u.hostname
        or not re.fullmatch(r"[a-z0-9._-]+", u.hostname)
    ):
        raise bad
    path = u.path.strip("/").removesuffix(".git")
    if "/" not in path or any(
        not re.fullmatch(r"[\w.+~-]+", p) or p in (".", "..") for p in path.split("/")
    ):
        raise bad
    port = u.port
    suffix = (
        f":{port}"
        if port and port != {"ssh": 22, "https": 443, "http": 80, "git": 9418}[u.scheme]
        else ""
    )
    return u.hostname + suffix + "/" + path
