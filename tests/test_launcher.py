import http.server
import json
import socket
import sys
import threading

import pytest

import config
import launcher


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def serve(handler_cls):
    server = http.server.HTTPServer(("127.0.0.1", 0), handler_cls)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


class OurApp(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps({"app": launcher.HEALTH_ID}).encode())

    def log_message(self, *a):
        pass


class SomethingElse(OurApp):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"hello")


def test_free_preferred_port_is_used():
    port = free_port()
    assert launcher.choose_port("127.0.0.1", port) == (port, False)


def test_existing_copy_of_the_app_is_detected():
    server = serve(OurApp)
    port = server.server_address[1]
    try:
        assert launcher.choose_port("127.0.0.1", port) == (port, True)
    finally:
        server.shutdown()


def test_a_busy_port_used_by_something_else_is_skipped():
    server = serve(SomethingElse)
    port = server.server_address[1]
    try:
        chosen, running = launcher.choose_port("127.0.0.1", port)
        assert chosen != port and not running
    finally:
        server.shutdown()


def test_gives_up_when_nothing_is_free(monkeypatch):
    monkeypatch.setattr(launcher, "_port_is_free", lambda h, p: False)
    monkeypatch.setattr(launcher, "is_our_app", lambda h, p: False)
    with pytest.raises(RuntimeError):
        launcher.choose_port("127.0.0.1", 8000, tries=3)


def test_version_flag(capsys):
    assert launcher.main(["--version"]) == 0
    assert config.APP_VERSION in capsys.readouterr().out


def test_second_launch_just_opens_the_running_app(monkeypatch, capsys):
    server = serve(OurApp)
    port = server.server_address[1]
    opened = []
    monkeypatch.setattr(launcher.webbrowser, "open", opened.append)
    try:
        assert launcher.main(["--port", str(port)]) == 0
    finally:
        server.shutdown()
    assert opened == [f"http://127.0.0.1:{port}/"]
    assert "already running" in capsys.readouterr().out


def test_banner_is_plain_ascii_for_old_windows_consoles():
    text = launcher.banner("http://127.0.0.1:8000/")
    assert text.isascii() and config.KOFI_URL in text and str(config.DATA_DIR) in text


@pytest.mark.parametrize(
    "platform,env_name,expected_tail",
    [("win32", "LOCALAPPDATA", "FigurePreOrderIndexer"), ("linux", "XDG_DATA_HOME", "FigurePreOrderIndexer")],
)
def test_packaged_program_keeps_data_in_a_per_user_folder(monkeypatch, tmp_path, platform, env_name, expected_tail):
    monkeypatch.delenv("FPI_DATA_DIR", raising=False)
    monkeypatch.setattr(config, "FROZEN", True)
    monkeypatch.setattr(sys, "platform", platform)
    monkeypatch.setenv(env_name, str(tmp_path))
    result = config._default_data_dir()
    assert result == tmp_path / expected_tail


def test_running_from_source_keeps_data_next_to_the_code(monkeypatch):
    monkeypatch.delenv("FPI_DATA_DIR", raising=False)
    monkeypatch.setattr(config, "FROZEN", False)
    assert config._default_data_dir() == config.Path(config.__file__).resolve().parent


def test_data_dir_override(monkeypatch, tmp_path):
    monkeypatch.setenv("FPI_DATA_DIR", str(tmp_path / "x"))
    assert config._default_data_dir() == tmp_path / "x"


@pytest.mark.parametrize("raw,expected", [
    (b"A=1\r\n", "1"), ("A=1\r\n".encode("utf-16"), "1"), (b"\xef\xbb\xbfA=1", "1"),
])
def test_env_files_in_any_windows_encoding(tmp_path, raw, expected):
    path = tmp_path / ".env"
    path.write_bytes(raw)
    assert config._read_env_text(path).strip().split("=")[1].strip() == expected


def test_broken_env_file_is_ignored_not_fatal(tmp_path):
    path = tmp_path / ".env"
    path.write_bytes(b"\xff\x00\xfe\x80\x81")
    assert config._read_env_text(path) is None
    config._load_dotenv(path)  # must not raise


def test_self_test_passes_in_a_normal_install(capsys):
    assert launcher.self_test() == 0
    out = capsys.readouterr().out
    assert "browser driver starts" in out and "FAIL" not in out
