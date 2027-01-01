import os, sys
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
import auth

PW = "Str0ng!Passw0rd"


def test_signup_login_and_lockout(tmp_path, monkeypatch):
    monkeypatch.setattr(auth, "DB", str(tmp_path / "u.db"))
    assert not auth.sign_up("ravi", "r@x.in", "weak", "weak")[0]
    assert auth.sign_up("Ravi", "r@x.in", PW, PW)[0]
    assert not auth.sign_up("ravi", "other@x.in", PW, PW)[0]
    assert auth.log_in("RAVI", PW) == (True, "ravi")
    for _ in range(5):
        assert not auth.log_in("ravi", "nope", now=1000)[0]
    assert auth.log_in("ravi", PW, now=1001) == (False, auth.BAD_LOGIN)
    assert auth.log_in("ravi", PW, now=1000 + auth.LOCK_SECONDS + 1)[0]


def test_username_allowed_in_password(tmp_path, monkeypatch):
    monkeypatch.setattr(auth, "DB", str(tmp_path / "u.db"))
    assert auth.sign_up("apeksha", "a@x.in", "Apeksha@12345", "Apeksha@12345") == (True, "apeksha")
