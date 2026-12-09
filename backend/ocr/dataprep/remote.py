"""Small HTTP helpers for fetching pinned dataset files (stdlib + pyarrow only).

Everything is fetched at a pinned Hugging Face revision (commit sha), so a
re-run sees exactly the same bytes even if the dataset is updated later.
Parquet files are read with HTTP range requests: only the footer and the
row groups that contain the selected rows are downloaded, not whole files.
"""

from __future__ import annotations

import collections
import io
import json
import time
import urllib.error
import urllib.parse
import urllib.request

USER_AGENT = "remmi-ocr-dataprep/0.2 (course project; python-urllib)"
HF = "https://huggingface.co"


def _request(url: str, headers: dict | None = None, retries: int = 3) -> bytes:
    hdrs = {"User-Agent": USER_AGENT, **(headers or {})}
    last: Exception | None = None
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=hdrs), timeout=120) as r:
                return r.read()
        except (urllib.error.URLError, TimeoutError) as e:  # HTTPError is a URLError
            if isinstance(e, urllib.error.HTTPError) and e.code in (401, 403, 404):
                raise
            last = e
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"GET {url} failed after {retries} attempts: {last}")


def get_bytes(url: str) -> bytes:
    return _request(url)


def get_json(url: str):
    return json.loads(_request(url))


def hf_dataset_info(repo: str) -> dict:
    """Dataset metadata from the Hub API (sha, licence, file list)."""
    return get_json(f"{HF}/api/datasets/{repo}")


def hf_file_url(repo: str, revision: str, path: str) -> str:
    return f"{HF}/datasets/{repo}/resolve/{revision}/{urllib.parse.quote(path)}"


class HTTPRangeFile(io.RawIOBase):
    """Read-only, seekable file over HTTP range requests, with a block cache.

    pyarrow.parquet.ParquetFile accepts any such file object, so it can read
    the footer and individual column chunks without downloading the file.
    """

    BLOCK = 1 << 20  # 1 MiB
    MAX_CACHED_BLOCKS = 16  # bounded, so reading a large column chunk does not keep it all in memory

    def __init__(self, url: str):
        super().__init__()
        self.url = url
        self.pos = 0
        self.size = self._probe_size()
        self._cache: collections.OrderedDict[int, bytes] = collections.OrderedDict()
        self.bytes_fetched = 0

    def _probe_size(self) -> int:
        req = urllib.request.Request(self.url, headers={"User-Agent": USER_AGENT, "Range": "bytes=0-0"})
        with urllib.request.urlopen(req, timeout=60) as r:
            cr = r.headers.get("Content-Range")  # "bytes 0-0/12345"
            if not cr or "/" not in cr:
                raise RuntimeError(f"server did not honour range request for {self.url}")
            self.url = r.geturl()  # reuse the resolved CDN URL for later requests
            return int(cr.rsplit("/", 1)[1])

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def tell(self) -> int:
        return self.pos

    def seek(self, offset: int, whence: int = io.SEEK_SET) -> int:
        base = {io.SEEK_SET: 0, io.SEEK_CUR: self.pos, io.SEEK_END: self.size}[whence]
        self.pos = max(0, base + offset)
        return self.pos

    def _block(self, i: int) -> bytes:
        if i in self._cache:
            self._cache.move_to_end(i)
        else:
            start = i * self.BLOCK
            end = min(self.size, start + self.BLOCK) - 1
            data = _request(self.url, {"Range": f"bytes={start}-{end}"})
            if len(data) != end - start + 1:
                raise RuntimeError(f"short range read {start}-{end} from {self.url}")
            self._cache[i] = data
            self.bytes_fetched += len(data)
            while len(self._cache) > self.MAX_CACHED_BLOCKS:
                self._cache.popitem(last=False)
        return self._cache[i]

    BIG_READ = 8 << 20  # reads at least this large bypass the block cache
    BIG_CHUNK = 32 << 20  # and are fetched in a few large requests (far fewer round trips)

    def read(self, n: int = -1) -> bytes:
        if n is None or n < 0:
            n = self.size - self.pos
        n = max(0, min(n, self.size - self.pos))
        if n >= self.BIG_READ:
            out = bytearray()
            while len(out) < n:
                start = self.pos
                end = start + min(self.BIG_CHUNK, n - len(out)) - 1
                data = _request(self.url, {"Range": f"bytes={start}-{end}"})
                if len(data) != end - start + 1:
                    raise RuntimeError(f"short range read {start}-{end} from {self.url}")
                out += data
                self.pos += len(data)
                self.bytes_fetched += len(data)
            return bytes(out)
        out = bytearray()
        while len(out) < n:
            i, off = divmod(self.pos, self.BLOCK)
            chunk = self._block(i)[off : off + n - len(out)]
            out += chunk
            self.pos += len(chunk)
        return bytes(out)

    def readinto(self, b) -> int:
        data = self.read(len(b))
        b[: len(data)] = data
        return len(data)


def read_parquet_rows(url: str, indices: list[int], columns: list[str] | None = None) -> dict[int, dict]:
    """Return {global_row_index: row_dict} for the requested rows of a remote Parquet file.

    Only the row groups that contain requested rows are downloaded.
    """
    import pyarrow.parquet as pq  # imported lazily: only dataset preparation needs it

    f = HTTPRangeFile(url)
    pf = pq.ParquetFile(f)
    starts, total = [], 0
    for g in range(pf.metadata.num_row_groups):
        starts.append(total)
        total += pf.metadata.row_group(g).num_rows
    wanted = sorted(set(indices))
    if wanted and (wanted[0] < 0 or wanted[-1] >= total):
        raise IndexError(f"row index out of range 0..{total - 1}")
    out: dict[int, dict] = {}
    for g, start in enumerate(starts):
        n = pf.metadata.row_group(g).num_rows
        in_group = [i for i in wanted if start <= i < start + n]
        if not in_group:
            continue
        table = pf.read_row_group(g, columns=columns)
        for i in in_group:
            out[i] = table.slice(i - start, 1).to_pylist()[0]
    return out


def parquet_num_rows(url: str) -> tuple[int, list[int]]:
    """Total rows and per-row-group row counts of a remote Parquet file (footer only)."""
    import pyarrow.parquet as pq

    pf = pq.ParquetFile(HTTPRangeFile(url))
    sizes = [pf.metadata.row_group(g).num_rows for g in range(pf.metadata.num_row_groups)]
    return sum(sizes), sizes
