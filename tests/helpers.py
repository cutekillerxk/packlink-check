import io
import json
import stat
import tarfile
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from packlink_check.cli import main


def cli(*args):
    output = io.StringIO()
    errors = io.StringIO()
    with redirect_stdout(output), redirect_stderr(errors):
        status = main([str(arg) for arg in args])
    return status, output.getvalue(), errors.getvalue()


def report(*args):
    status, output, error = cli(*args, "--json")
    if error:
        raise AssertionError(f"unexpected stderr: {error!r}")
    return status, json.loads(output)


def tar_fixture(path: Path, entries, *, mode="w", fmt=tarfile.PAX_FORMAT):
    with tarfile.open(path, mode, format=fmt) as archive:
        for name, value in entries:
            item = tarfile.TarInfo(name)
            stream = None
            if isinstance(value, bytes):
                item.size = len(value)
                stream = io.BytesIO(value)
            elif isinstance(value, str):
                item.type = tarfile.SYMTYPE
                item.linkname = value
            elif value is None:
                item.type = tarfile.DIRTYPE
            else:
                item.type, item.linkname = value
            archive.addfile(item, stream)


def zip_fixture(path: Path, entries, *, compression=zipfile.ZIP_STORED, force_zip64=False):
    with zipfile.ZipFile(path, "w") as archive:
        for name, value in entries:
            item = zipfile.ZipInfo(name)
            item.create_system = 3
            item.compress_type = compression
            if isinstance(value, bytes):
                item.external_attr = (stat.S_IFREG | 0o644) << 16
            elif isinstance(value, str):
                item.external_attr = (stat.S_IFLNK | 0o777) << 16
                value = value.encode()
            else:
                item.external_attr = (stat.S_IFDIR | 0o755) << 16
                value = b""
            with archive.open(item, "w", force_zip64=force_zip64) as stream:
                stream.write(value)
