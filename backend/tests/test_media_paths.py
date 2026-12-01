import os
from pathlib import Path

from sweeparr.api.schemas import GeneralSettings, PathMapping
from sweeparr.media_paths import NOT_MOUNTED, check_mapping, map_path, safe_file_for_delete


def pm(jf, local):
    return PathMapping(jellyfin_prefix=jf, local_prefix=str(local))


def test_map_path_longest_prefix():
    maps = [pm("/media", "/a"), pm("/media/movies", "/b")]
    assert map_path("/media/movies/Dune/x.mkv", maps) == Path("/b", "Dune", "x.mkv")
    assert map_path("/media/tv/x.mkv", maps) == Path("/a", "tv", "x.mkv")
    assert map_path("/media/moviesX/x.mkv", maps) == Path("/a", "moviesX", "x.mkv")


def test_map_path_windows_backslashes():
    maps = [pm("D:\\Media\\Movies\\", "/mnt/movies")]
    assert maps[0].jellyfin_prefix == "D:/Media/Movies"
    assert map_path(r"D:\Media\Movies\Dune\x.mkv", maps) == Path("/mnt/movies", "Dune", "x.mkv")
    assert map_path(r"d:\media\movies\Dune\x.mkv", maps) is None  # prefix is case-sensitive


def test_map_path_none_without_mapping():
    assert map_path("/media/movies/x.mkv", []) is None
    assert map_path("/other/x.mkv", [pm("/media", "/a")]) is None


def test_general_settings_drop_empty_mappings():
    g = GeneralSettings(media_path_mappings=[
        {"jellyfinPrefix": " /media/ ", "localPrefix": "/mnt/m/"},
        {"jellyfinPrefix": "", "localPrefix": "/x"},
    ])
    assert [m.model_dump() for m in g.media_path_mappings] == [
        {"jellyfin_prefix": "/media", "local_prefix": "/mnt/m"}
    ]


def _movies(tmp_path):
    root = tmp_path / "movies"
    (root / "Dune").mkdir(parents=True)
    (root / "Dune" / "x.mkv").write_bytes(b"x" * 7)
    return root, [pm("/media/movies", root)]


def test_safe_file_ok(tmp_path):
    root, maps = _movies(tmp_path)
    assert safe_file_for_delete("/media/movies/Dune/x.mkv", 7, maps) == (root / "Dune" / "x.mkv").resolve()


def test_safe_file_rejects_traversal(tmp_path):
    root, maps = _movies(tmp_path)
    (tmp_path / "etc").mkdir()
    (tmp_path / "etc" / "passwd").write_bytes(b"x" * 7)
    assert safe_file_for_delete("/media/movies/../etc/passwd", 7, maps) == "path escapes media folder"


def test_safe_file_rejects_directory(tmp_path):
    root, maps = _movies(tmp_path)
    assert safe_file_for_delete("/media/movies/Dune", 0, maps) == "not a regular file"
    assert safe_file_for_delete("/media/movies", 0, maps) == "path escapes media folder"


def test_safe_file_rejects_size_mismatch(tmp_path):
    root, maps = _movies(tmp_path)
    assert safe_file_for_delete("/media/movies/Dune/x.mkv", 8, maps) == "size mismatch (7 vs 8)"


def test_safe_file_missing_and_unmounted(tmp_path):
    root, maps = _movies(tmp_path)
    assert safe_file_for_delete("/media/movies/Dune/y.mkv", 7, maps) == "file not found"
    assert safe_file_for_delete("/elsewhere/x.mkv", 7, maps) == NOT_MOUNTED
    gone = [pm("/media/movies", tmp_path / "not-mounted")]
    assert safe_file_for_delete("/media/movies/Dune/x.mkv", 7, gone) == NOT_MOUNTED


def test_check_mapping(tmp_path):
    root, maps = _movies(tmp_path)
    assert check_mapping(maps[0]) is None
    assert check_mapping(pm("/m", tmp_path / "nope")) == "folder not found inside Sweeparr"
    assert check_mapping(pm("/m", root / "Dune" / "x.mkv")) == "not a folder"
    if os.name != "nt":
        os.chmod(root, 0o500)
        try:
            assert check_mapping(maps[0]) == "folder is not writable"
        finally:
            os.chmod(root, 0o700)
