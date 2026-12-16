"""ZIPs sintéticos construídos em memória."""

import io
import stat
import zipfile

import pytest

from app.core.errors import AppError
from app.core.zip_safety import ZipLimits, read_zip


def make_zip(*members, compression=zipfile.ZIP_DEFLATED) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression) as archive:
        for name, content in members:
            archive.writestr(name, content)
    return buffer.getvalue()


def error_code(data: bytes, limits: ZipLimits = ZipLimits()) -> str:
    with pytest.raises(AppError) as caught:
        read_zip(data, allowed_extensions=(".xml",), limits=limits)
    assert "segredo" not in caught.value.message
    return caught.value.code


def test_reads_members_in_memory_without_names():
    data = make_zip(("pasta/", ""), ("pasta/a.XML", "<a/>"), ("b.xml", "<b/>"))
    members = read_zip(data, allowed_extensions=(".xml",))
    assert [m.data for m in members] == [b"<a/>", b"<b/>"]
    assert "pasta" not in repr(members)


@pytest.mark.parametrize(
    "name",
    ["../segredo.xml", "a/../../segredo.xml", "/etc/segredo.xml", "C:/segredo.xml", "a\nb.xml"],
)
def test_path_traversal_and_dangerous_names(name):
    assert error_code(make_zip((name, "<a/>"))) == "zip_unsafe_name"


def test_backslash_is_rejected_even_when_zipfile_normalizes_it():
    data = make_zip(("aa/segredo.xml", "<a/>")).replace(b"aa/segredo", b"..\\segredo")
    assert error_code(data) == "zip_unsafe_name"


def test_symlink_is_rejected():
    info = zipfile.ZipInfo("link.xml")
    info.external_attr = (stat.S_IFLNK | 0o777) << 16
    assert error_code(make_zip((info, "/etc/passwd"))) == "zip_unsafe_name"


def test_zip_bomb_is_rejected_before_reading():
    assert error_code(make_zip(("a.xml", b"0" * 1_500_000))) == "zip_suspicious_ratio"


def test_size_and_count_limits():
    stored = zipfile.ZIP_STORED
    two = make_zip(("a.xml", "12345"), ("b.xml", "12345"), compression=stored)
    assert error_code(two, ZipLimits(max_members=1)) == "zip_too_many_members"
    assert error_code(two, ZipLimits(max_member_bytes=4)) == "zip_member_too_large"
    assert error_code(two, ZipLimits(max_total_bytes=9)) == "zip_too_large"
    many = make_zip(*((f"{n}.xml", "<a/>") for n in range(300)))
    assert error_code(many) == "zip_too_many_members"


@pytest.mark.parametrize("name", ["a.exe", "nested.zip", "segredo"])
def test_unsupported_members_reject_the_archive(name):
    assert error_code(make_zip(("ok.xml", "<a/>"), (name, "x"))) == "zip_unsupported_member"


def test_encrypted_flag_is_rejected():
    data = bytearray(make_zip(("a.xml", "<a/>")))
    data[data.index(b"PK\x01\x02") + 8] |= 0x1
    assert error_code(bytes(data)) == "zip_encrypted"


def test_duplicated_names():
    with pytest.warns(UserWarning):
        data = make_zip(("a.xml", "<a/>"), ("a.xml", "<b/>"))
    assert error_code(data) == "zip_duplicated_name"


def test_corrupted_and_empty_archives():
    good = make_zip(("a.xml", "<aaaa/>"), compression=zipfile.ZIP_STORED)
    assert error_code(good.replace(b"<aaaa/>", b"<bbbb/>")) == "zip_invalid"  # CRC
    assert error_code(b"PK\x03\x04lixo") == "zip_invalid"
    assert error_code(make_zip()) == "zip_empty"
