"""The phone app's guided setup (jarvis/phone_setup.py): finding Tailscale, reading what
it is doing, the check-up, port choice and the QR code. Tailscale itself is never run:
a stand-in answers its commands."""

import json
import sys

import pytest

if sys.platform != "win32":                    # lets these tests run on Linux/macOS too
    from unittest import mock
    sys.modules.setdefault("winsound", mock.MagicMock())

from jarvis import mobile, phone_setup as ps  # noqa: E402

HOST = "aaronspc.tailf2e39f.ts.net"


def serve_json(proxy="http://127.0.0.1:8787", funnel=False, path="/"):
    return json.dumps({"TCP": {"443": {"HTTPS": True}},
                       "Web": {f"{HOST}:443": {"Handlers": {path: {"Proxy": proxy}}}},
                       **({"AllowFunnel": {f"{HOST}:443": True}} if funnel else {})})


@pytest.fixture
def tailscale(monkeypatch):
    """A stand-in `tailscale`: set .answers[("serve", "status", "--json")] = (code, out, err)."""
    class Fake:
        answers = {}
        calls = []
    fake = Fake()

    def run(args, timeout=30):
        fake.calls.append(list(args))
        return fake.answers.get(tuple(args), (0, "", ""))
    monkeypatch.setattr(ps, "run", run)
    monkeypatch.setattr(ps, "find_tailscale", lambda: "C:/ts/tailscale.exe")
    return fake


def test_tailscale_is_found_in_its_usual_folder(monkeypatch, tmp_path):
    monkeypatch.setattr(ps.shutil, "which", lambda name: None)
    monkeypatch.setattr(ps.os, "environ", {"ProgramFiles": str(tmp_path)})
    assert ps.find_tailscale() == "" or "Tailscale" in ps.find_tailscale()
    (tmp_path / "Tailscale").mkdir()
    (tmp_path / "Tailscale" / "tailscale.exe").write_text("x")
    assert ps.find_tailscale().endswith("tailscale.exe")
    monkeypatch.setattr(ps.shutil, "which", lambda name: "C:/on/the/path/tailscale.exe")
    assert ps.find_tailscale() == "C:/on/the/path/tailscale.exe"


def test_a_missing_tailscale_never_raises(monkeypatch):
    monkeypatch.undo()
    monkeypatch.setattr(ps, "find_tailscale", lambda: "")
    code, out, err = ps.run(["status"])
    assert code != 0 and "isn't installed" in err


def test_it_reads_the_tailnet_name_and_state(tailscale):
    tailscale.answers[("status", "--json")] = (0, json.dumps(
        {"BackendState": "Running", "Self": {"DNSName": HOST + "."}}), "")
    assert ps.tailnet() == {"state": "Running", "name": HOST}
    tailscale.answers[("status", "--json")] = (1, "Logged out.", "")
    assert ps.tailnet() is None


def test_it_sees_when_the_app_is_published(tailscale):
    tailscale.answers[("serve", "status", "--json")] = (0, serve_json(), "")
    info = ps.serve_info(8787)
    assert info == {"published": True, "address": f"https://{HOST}", "funnel": False, "taken": ""}
    assert ps.serve_info(9999)["published"] is False


def test_it_notices_the_public_internet_option(tailscale):
    tailscale.answers[("serve", "status", "--json")] = (0, serve_json(funnel=True), "")
    assert ps.serve_info(8787)["funnel"] is True


def test_it_does_not_replace_something_else_on_the_address(tailscale):
    tailscale.answers[("serve", "status", "--json")] = (0, serve_json("http://127.0.0.1:3000"), "")
    info = ps.serve_info(8787)
    assert not info["published"] and info["taken"] == "http://127.0.0.1:3000"
    assert ps.address_for(HOST, ps.SPARE_HTTPS_PORT) == f"https://{HOST}:8443"
    assert ps.address_for(HOST) == f"https://{HOST}"


def test_nothing_published_gives_an_empty_answer(tailscale):
    tailscale.answers[("serve", "status", "--json")] = (0, "", "")
    assert ps.serve_info(8787)["published"] is False


def test_publishing_uses_serve_and_never_funnel(tailscale):
    ok, _ = ps.publish(8787)
    assert ok
    assert tailscale.calls == [["serve", "--bg", "--https=443", "http://127.0.0.1:8787"]]
    assert not any("funnel" in call for call in tailscale.calls)


def test_a_https_problem_comes_with_the_fix(tailscale):
    tailscale.answers[("serve", "--bg", "--https=443", "http://127.0.0.1:8787")] = (
        1, "", "HTTPS cert not enabled for your tailnet")
    ok, message = ps.publish(8787)
    assert not ok and "Enable HTTPS" in message and ps.DNS_PAGE in message


def test_the_port_moves_if_something_else_has_it(monkeypatch, tmp_path):
    monkeypatch.setattr(mobile.profile, "data_file", lambda name: str(tmp_path / name))
    monkeypatch.setattr(mobile, "PORT", 8787)
    busy = {8787, 8788}
    monkeypatch.setattr(ps, "port_in_use", lambda port: port in busy)
    monkeypatch.setattr(ps, "health", lambda url, timeout=8: False)
    assert ps.choose_port() == 8789 and mobile.port() == 8789      # remembered


def test_our_own_server_keeps_its_port(monkeypatch, tmp_path):
    monkeypatch.setattr(mobile.profile, "data_file", lambda name: str(tmp_path / name))
    monkeypatch.setattr(mobile, "PORT", 8787)
    monkeypatch.setattr(ps, "port_in_use", lambda port: True)
    monkeypatch.setattr(ps, "health", lambda url, timeout=8: True)     # JARVIS is on it
    assert ps.choose_port() == 8787


def test_the_port_setting_is_checked(monkeypatch, tmp_path):
    monkeypatch.setattr(mobile.profile, "data_file", lambda name: str(tmp_path / name))
    for bad in (0, 80, 70000):
        with pytest.raises(ValueError):
            mobile.set_port(bad)
    (tmp_path / mobile.CONFIG_FILE).write_text("not json")
    assert mobile.port() == mobile.PORT


def healthy(monkeypatch, tailscale, funnel=False):
    monkeypatch.setattr(mobile, "is_set_up", lambda: True)
    monkeypatch.setattr(ps, "setting_on", lambda: True)
    monkeypatch.setattr(ps, "health", lambda url, timeout=8: True)
    tailscale.answers[("status", "--json")] = (0, json.dumps(
        {"BackendState": "Running", "Self": {"DNSName": HOST + "."}}), "")
    tailscale.answers[("serve", "status", "--json")] = (0, serve_json(funnel=funnel), "")


def test_the_checkup_passes_when_everything_works(monkeypatch, tailscale):
    healthy(monkeypatch, tailscale)
    checks = ps.all_checks()
    assert all(check.ok for check in checks), [c for c in checks if not c.ok]
    assert any("public internet" in check.name for check in checks)


def test_the_checkup_says_how_to_fix_each_problem(monkeypatch, tailscale):
    healthy(monkeypatch, tailscale, funnel=True)
    broken = [c for c in ps.all_checks() if not c.ok]
    assert [c.name for c in broken] == ["Not open to the public internet"]
    assert "funnel" in broken[0].fix

    monkeypatch.setattr(mobile, "is_set_up", lambda: False)
    monkeypatch.setattr(ps, "find_tailscale", lambda: "")
    checks = ps.all_checks()
    assert [c.ok for c in checks[:2]] == [False, True] and not checks[-1].ok
    assert ps.INSTALL_PAGE in checks[-1].fix and all(c.fix for c in checks if not c.ok)


def test_signed_out_tailscale_stops_the_checkup_with_advice(monkeypatch, tailscale):
    healthy(monkeypatch, tailscale)
    tailscale.answers[("status", "--json")] = (0, json.dumps(
        {"BackendState": "NeedsLogin", "Self": {"DNSName": ""}}), "")
    checks = ps.all_checks()
    assert not checks[-1].ok and "sign in" in checks[-1].fix


def test_the_qr_code_is_drawn_from_the_address():
    pytest.importorskip("qrcode")
    lines = ps.qr_lines(f"https://{HOST}/")
    assert len(lines) > 10 and len({len(line) for line in lines}) == 1
    assert set("".join(lines)) <= set("█▀▄ #")


def test_without_the_qrcode_package_there_are_just_no_lines(monkeypatch):
    monkeypatch.setitem(sys.modules, "qrcode", None)      # makes "import qrcode" fail
    assert ps.qr_lines("https://example.ts.net/") == []
