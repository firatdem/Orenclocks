import re

from flask import request
from werkzeug.security import generate_password_hash

from orenclocks.errors import Problem


def body(required, optional=()):
    data = request.get_json(silent=True)
    if (
        not isinstance(data, dict)
        or not set(required) <= data.keys()
        or data.keys() - set(required) - set(optional)
    ):
        raise Problem(400, "invalid_body", "Send a JSON object with the required fields only.")
    return data


def positive_id(value):
    if type(value) is not int or not 0 < value <= 2**63 - 1:
        raise Problem(422, "invalid_id", "Choose a valid identifier.")
    return value


def username(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-zA-Z0-9_.-]{3,64}", value.strip()):
        raise Problem(422, "invalid_username", "Use 3–64 letters, numbers, dots, dashes or underscores.")
    return value.strip().lower()


def password_hash(value):
    if not isinstance(value, str) or not 12 <= len(value) <= 128 or not value.strip():
        raise Problem(422, "invalid_password", "Choose a password of 12–128 characters.")
    return generate_password_hash(value, method="scrypt")
