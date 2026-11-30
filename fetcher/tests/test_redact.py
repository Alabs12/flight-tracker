"""Actions logs of a public repo are public."""

import logging

import pytest

from flight_tracker import cli, db
from flight_tracker.redact import RedactingFormatter, redact


@pytest.mark.parametrize(
    ("text", "secret"),
    [
        ("connect postgresql://u:p@ep-x-pooler.eu-central-1.aws.neon.tech/db?sslmode=require failed", "ep-x"),
        ('connection to server at "ep-cool-1.eu-central-1.aws.neon.tech" (3.12.7.9), port 5432 failed', "ep-cool"),
        ('connection to server at "x" (3.12.7.9), port 5432 failed', "3.12.7.9"),
        ('at "2a05:d014:aa:bb00:1234:5678:9abc:def0" failed', "2a05:d014"),
        ('password authentication failed for user "neondb_owner"', "neondb_owner"),
        ("https://api.telegram.org/bot" + "123456789" + ":" + "AA" + "x" * 33 + "/sendMessage", "123456789"),
        ("token " + "ghp_" + "a" * 36, "ghp_a"),
    ],
)
def test_private_parts_disappear(text, secret):
    assert secret not in redact(text)


@pytest.mark.parametrize("text", ["fastapi 3.1.0", "kiwi:out:BSL:2027-02-05:1800", "18:00:00", "BSL-NBE 08:35 €47", "Wizz 29.27.0"])
def test_ordinary_text_stays(text):
    assert redact(text) == text


def test_tracebacks_are_covered():
    try:
        raise RuntimeError("postgresql://u:secret@h/db")
    except RuntimeError as exc:
        record = logging.LogRecord("x", logging.ERROR, "f", 1, "failed", (), (type(exc), exc, exc.__traceback__))
    assert "secret" not in RedactingFormatter("%(message)s").format(record)


def test_connection_error_is_short_and_safe(monkeypatch, capsys):
    monkeypatch.setenv("DATABASE_URL", "postgresql://topuser:topsecret@127.0.0.1:9/none")
    assert cli.main(["migrate"]) == 1
    output = capsys.readouterr()
    assert "no database connection" in output.err
    assert not any(x in output.err + output.out for x in ("topuser", "topsecret", "127.0.0.1", "Traceback"))
    with pytest.raises(db.DatabaseUnavailable):
        db.connect("postgresql://topuser:topsecret@127.0.0.1:9/none")
