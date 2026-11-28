import re


def valid_username(name):
    return bool(re.fullmatch(r"[a-z][a-z0-9_-]{0,30}", name)) and name != "root"


def valid_password(password):
    return 8 <= len(password) <= 128 and not any(c in password for c in "\n\r\0")
