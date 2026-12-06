import pytest

from app.paths import PathNotAllowed, resolve_allowed


def test_path_inside_allowed(tmp_path):
    (tmp_path / "a.txt").write_text("x")
    assert resolve_allowed(str(tmp_path / "a.txt"), (tmp_path,)) == (tmp_path / "a.txt").resolve()


def test_allowed_root_by_name(tmp_path):
    root = tmp_path / "Downloads"
    root.mkdir()
    assert resolve_allowed("downloads", (root,)) == root.resolve()


def test_relative_inside_root(tmp_path):
    root = tmp_path / "Documents"
    (root / "reports").mkdir(parents=True)
    assert resolve_allowed(r"Documents\reports", (root,)) == (root / "reports").resolve()


@pytest.mark.parametrize("raw", [r"..\..\Windows\win.ini", r"C:\Windows\win.ini", r"D:\secret.txt"])
def test_path_escape_refused(tmp_path, raw):
    target = str(tmp_path / raw) if raw.startswith("..") else raw
    with pytest.raises(PathNotAllowed):
        resolve_allowed(target, (tmp_path,))


def test_denied_folder_inside_allowed(tmp_path):
    bot = tmp_path / "deskhand"
    bot.mkdir()
    (bot / ".env").write_text("secret")
    with pytest.raises(PathNotAllowed):
        resolve_allowed(str(bot / ".env"), (tmp_path,), denied=(bot,))
    with pytest.raises(PathNotAllowed):
        resolve_allowed(str(bot), (tmp_path,), denied=(bot,))


def test_relative_escape_refused(tmp_path):
    root = tmp_path / "Documents"
    root.mkdir()
    with pytest.raises(PathNotAllowed):
        resolve_allowed(r"Documents\..\..\secret.txt", (root,))
