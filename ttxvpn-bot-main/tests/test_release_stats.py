from scripts.release_stats import count_lines


def test_numstat_handles_renames_unusual_names_binary_and_source_subtotals():
    stats = count_lines(
        b"4\t2\tconfig.py\0"
        b"3\t1\t\0old.py\0tests/new\tname\n.py\0"
        b"2\t0\tscripts/check.sh\0"
        b"1\t0\tmigrations/001.sql\0"
        b"10\t8\tdocs/a.md\0"
        b"-\t-\tassets/image.png\0"
        b"0\t0\t\0old.png\0new.png\0"
    )
    assert stats["application"] == {"added": 4, "deleted": 2}
    assert stats["tests"] == {"added": 3, "deleted": 1}
    assert stats["scripts"] == {"added": 2, "deleted": 0}
    assert stats["migrations"] == {"added": 1, "deleted": 0}
    assert stats["source"] == {"added": 10, "deleted": 3}
    assert stats["all_text"] == {"added": 20, "deleted": 11}
    assert stats["binary_files"] == 1


def test_deleted_and_renamed_source_is_counted_once():
    stats = count_lines(b"0\t5\tremoved.py\0" b"1\t2\t\0tests/old.py\0scripts/new.py\0")
    assert stats["source"] == {"added": 1, "deleted": 7}
    assert stats["tests"] == {"added": 1, "deleted": 2}
    assert stats["scripts"] == {"added": 0, "deleted": 0}
