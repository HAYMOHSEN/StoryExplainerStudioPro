"""Minimal, dependency-free MSIX packer and verifier.

pack(layout_dir, out_file)  -> writes an unsigned .msix (the Store signs it on ingestion)
verify(msix_file)           -> re-reads the package and checks every block against the block map

Format notes (MSIX/APPX = OPC zip):
  * every payload file is stored in 64 KiB blocks; each block is deflated independently
    (Z_FULL_FLUSH between blocks) so it can be verified and patched on its own;
  * AppxBlockMap.xml lists each file with the SHA-256 of every uncompressed block and the
    compressed size of that block; it is followed by [Content_Types].xml;
  * zip part names are percent-encoded, block map names use backslashes.
On Windows, Microsoft's MakeAppx.exe can repack the same layout (see Build-StorePackage.ps1).
"""
from __future__ import annotations

import base64
import hashlib
import os
import struct
import sys
import xml.etree.ElementTree as ET
import zlib
from pathlib import Path
from urllib.parse import quote

BLOCK = 65536
STORE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".zip", ".m4a", ".mp3", ".mp4", ".7z", ".gz", ".woff2", ".msix", ".appx"}
CONTENT_TYPES = {
    "dll": "application/x-msdownload", "exe": "application/x-msdownload", "pyd": "application/x-msdownload",
    "png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "gif": "image/gif", "ico": "image/vnd.microsoft.icon",
    "svg": "image/svg+xml", "webp": "image/webp", "xml": "application/xml", "txt": "text/plain", "json": "application/json",
    "ttf": "application/x-font-ttf", "m4a": "audio/mp4", "html": "text/html", "md": "text/markdown",
}
SPECIAL = {"AppxBlockMap.xml", "[Content_Types].xml", "AppxSignature.p7x", "AppxMetadata/CodeIntegrity.cat"}
BM_NS = "http://schemas.microsoft.com/appx/2010/blockmap"
DOS_TIME, DOS_DATE = 0, (2026 - 1980) << 9 | 1 << 5 | 1


def part_name(rel: str) -> str:
    return quote(rel.replace("\\", "/"), safe="/-._~")


def _deflate_blocks(data: bytes) -> tuple[bytes, list[tuple[str, int | None]]]:
    blocks = []
    out = []
    comp = zlib.compressobj(9, zlib.DEFLATED, -15, 9)
    n = max(1, (len(data) + BLOCK - 1) // BLOCK)
    for i in range(n):
        chunk = data[i * BLOCK:(i + 1) * BLOCK]
        piece = comp.compress(chunk) + comp.flush(zlib.Z_FINISH if i == n - 1 else zlib.Z_FULL_FLUSH)
        out.append(piece)
        blocks.append((base64.b64encode(hashlib.sha256(chunk).digest()).decode(), len(piece)))
    return b"".join(out), blocks


def _stored_blocks(data: bytes) -> list[tuple[str, int | None]]:
    return [(base64.b64encode(hashlib.sha256(data[i:i + BLOCK]).digest()).decode(), None) for i in range(0, len(data), BLOCK)]


class _ZipWriter:
    def __init__(self, fh):
        self.fh = fh
        self.central = []

    def add(self, name: str, data: bytes, compressed: bytes | None) -> int:
        """Writes a local header + data. Returns the local header size."""
        name_b = name.encode("utf-8")
        method = 8 if compressed is not None else 0
        payload = compressed if compressed is not None else data
        crc = zlib.crc32(data) & 0xFFFFFFFF
        if len(data) >= 0xFFFFFFFF or len(payload) >= 0xFFFFFFFF:
            raise ValueError(f"{name}: files over 4 GB are not supported")
        offset = self.fh.tell()
        flags = 0x0800 if any(b > 127 for b in name_b) else 0
        lfh = struct.pack("<IHHHHHIIIHH", 0x04034B50, 20, flags, method, DOS_TIME, DOS_DATE, crc, len(payload), len(data), len(name_b), 0)
        self.fh.write(lfh + name_b)
        self.fh.write(payload)
        self.central.append((name_b, flags, method, crc, len(payload), len(data), offset))
        return len(lfh) + len(name_b)

    def close(self):
        start = self.fh.tell()
        for name_b, flags, method, crc, csize, usize, offset in self.central:
            self.fh.write(struct.pack("<IHHHHHHIIIHHHHHII", 0x02014B50, 20, 20, flags, method, DOS_TIME, DOS_DATE, crc, csize, usize,
                                      len(name_b), 0, 0, 0, 0, 0, offset))
            self.fh.write(name_b)
        size = self.fh.tell() - start
        if len(self.central) > 0xFFFF:
            raise ValueError("too many files for a standard zip")
        self.fh.write(struct.pack("<IHHHHIIH", 0x06054B50, 0, 0, len(self.central), len(self.central), size, start, 0))


def _content_types(exts: set[str], overrides: list[str]) -> bytes:
    ct = ['<?xml version="1.0" encoding="UTF-8"?>',
          '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">']
    for e in sorted(exts):
        ct.append(f'<Default Extension="{e}" ContentType="{CONTENT_TYPES.get(e, "application/octet-stream")}"/>')
    ct.append('<Override PartName="/AppxManifest.xml" ContentType="application/vnd.ms-appx.manifest+xml"/>')
    ct.append('<Override PartName="/AppxBlockMap.xml" ContentType="application/vnd.ms-appx.blockmap+xml"/>')
    for o in overrides:
        ct.append(f'<Override PartName="{o}" ContentType="application/octet-stream"/>')
    ct.append("</Types>")
    return "".join(ct).encode("utf-8")


def _deflate_all(data: bytes) -> bytes:
    c = zlib.compressobj(9, zlib.DEFLATED, -15)
    return c.compress(data) + c.flush()


def pack(layout: str | os.PathLike, out_file: str | os.PathLike, progress=None) -> dict:
    layout = Path(layout)
    files = []
    for root, dirs, names in os.walk(layout):
        dirs.sort()
        for n in sorted(names):
            rel = (Path(root) / n).relative_to(layout).as_posix()
            if rel not in SPECIAL:
                files.append(rel)
    if "AppxManifest.xml" not in files:
        raise FileNotFoundError("AppxManifest.xml missing from the layout")
    files.remove("AppxManifest.xml")
    files.append("AppxManifest.xml")  # MakeAppx also writes the manifest after the payload
    ET.register_namespace("", BM_NS)
    bm = ET.Element(f"{{{BM_NS}}}BlockMap", {"HashMethod": "http://www.w3.org/2001/04/xmlenc#sha256"})
    exts: set[str] = set()
    overrides: list[str] = []
    total_u = total_c = 0
    building = Path(str(out_file) + ".building")
    with open(building, "wb") as fh:
        z = _ZipWriter(fh)
        for i, rel in enumerate(files):
            data = (layout / rel).read_bytes()
            ext = os.path.splitext(rel)[1].lower()
            comp, blocks = None, _stored_blocks(data)
            if data and ext not in STORE_EXTS:
                c, b = _deflate_blocks(data)
                if len(c) < len(data):
                    comp, blocks = c, b
            name = part_name(rel)
            lfh = z.add(name, data, comp)
            fe = ET.SubElement(bm, f"{{{BM_NS}}}File", {"Name": rel.replace("/", "\\"), "Size": str(len(data)), "LfhSize": str(lfh)})
            for h, size in blocks:
                attrs = {"Hash": h}
                if size is not None:
                    attrs["Size"] = str(size)
                ET.SubElement(fe, f"{{{BM_NS}}}Block", attrs)
            if rel != "AppxManifest.xml":
                e = ext.lstrip(".")
                if e:
                    exts.add(e)
                else:
                    overrides.append("/" + name)
            total_u += len(data)
            total_c += len(comp) if comp is not None else len(data)
            if progress and i % 200 == 0:
                progress(i, len(files))
        bm_xml = b'<?xml version="1.0" encoding="UTF-8"?>' + ET.tostring(bm, encoding="utf-8", xml_declaration=False)
        z.add("AppxBlockMap.xml", bm_xml, _deflate_all(bm_xml))
        ct_xml = _content_types(exts, overrides)
        z.add("[Content_Types].xml", ct_xml, _deflate_all(ct_xml))
        z.close()
    os.replace(building, out_file)
    return {"files": len(files), "uncompressed": total_u, "compressed": total_c, "package_bytes": os.path.getsize(out_file)}


# ----------------------------------------------------------------- verify
def _read_entries(fh):
    fh.seek(-22, os.SEEK_END)
    sig, _, _, n, n2, size, start, clen = struct.unpack("<IHHHHIIH", fh.read(22))
    if sig != 0x06054B50:
        raise ValueError("end of central directory not found (comment or zip64 not expected)")
    fh.seek(start)
    entries = []
    for _ in range(n):
        hdr = struct.unpack("<IHHHHHHIIIHHHHHII", fh.read(46))
        name = fh.read(hdr[10]).decode("utf-8")
        fh.read(hdr[11] + hdr[12])
        entries.append({"name": name, "method": hdr[4], "crc": hdr[7], "csize": hdr[8], "usize": hdr[9], "offset": hdr[16]})
    return entries


def verify(path: str | os.PathLike) -> list[str]:
    """Returns a list of problems (empty when the package is consistent)."""
    problems: list[str] = []
    with open(path, "rb") as fh:
        entries = _read_entries(fh)
        names = [e["name"] for e in entries]
        if names[-1] != "[Content_Types].xml" or names[-2] != "AppxBlockMap.xml":
            problems.append("block map and content types must be the last two parts")
        by_name = {e["name"]: e for e in entries}

        def read(e):
            fh.seek(e["offset"])
            h = struct.unpack("<IHHHHHIIIHH", fh.read(30))
            if h[0] != 0x04034B50:
                raise ValueError("bad local header for " + e["name"])
            fh.read(h[9] + h[10])
            return 30 + h[9] + h[10], fh.read(e["csize"])

        _, raw = read(by_name["AppxBlockMap.xml"])
        bm = ET.fromstring(zlib.decompress(raw, -15) if by_name["AppxBlockMap.xml"]["method"] == 8 else raw)
        listed = set()
        for fe in bm.findall(f"{{{BM_NS}}}File"):
            win_name = fe.get("Name")
            zname = part_name(win_name.replace("\\", "/"))
            listed.add(zname)
            e = by_name.get(zname)
            if e is None:
                problems.append(f"{win_name}: in block map but not in package")
                continue
            lfh_size, payload = read(e)
            if int(fe.get("LfhSize")) != lfh_size:
                problems.append(f"{win_name}: LfhSize mismatch")
            blocks = fe.findall(f"{{{BM_NS}}}Block")
            data = bytearray()
            pos = 0
            for i, b in enumerate(blocks):
                if b.get("Size") is not None:
                    size = int(b.get("Size"))
                    piece = payload[pos:pos + size]
                    pos += size
                    try:
                        chunk = zlib.decompressobj(-15).decompress(piece)  # each block must decode on its own
                    except zlib.error as err:
                        problems.append(f"{win_name}: block {i} not independently decodable ({err})")
                        break
                else:
                    chunk = payload[i * BLOCK:(i + 1) * BLOCK]
                if base64.b64encode(hashlib.sha256(chunk).digest()).decode() != b.get("Hash"):
                    problems.append(f"{win_name}: block {i} hash mismatch")
                    break
                data += chunk
            if len(data) != int(fe.get("Size")):
                problems.append(f"{win_name}: size {len(data)} != {fe.get('Size')}")
            elif (zlib.crc32(bytes(data)) & 0xFFFFFFFF) != e["crc"]:
                problems.append(f"{win_name}: CRC mismatch")
        for n in names:
            if n not in listed and n not in ("AppxBlockMap.xml", "[Content_Types].xml"):
                problems.append(f"{n}: in package but not in block map")
        _, raw = read(by_name["[Content_Types].xml"])
        ct = ET.fromstring(zlib.decompress(raw, -15) if by_name["[Content_Types].xml"]["method"] == 8 else raw)
        ns = "{http://schemas.openxmlformats.org/package/2006/content-types}"
        defaults = {d.get("Extension").lower() for d in ct.findall(ns + "Default")}
        overrides = {o.get("PartName") for o in ct.findall(ns + "Override")}
        for n in names:
            if n in ("[Content_Types].xml",):
                continue
            ext = os.path.splitext(n)[1].lstrip(".").lower()
            if "/" + n not in overrides and ext not in defaults:
                problems.append(f"{n}: no content type")
    return problems


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "verify":
        probs = verify(sys.argv[2])
        print("\n".join(probs) or "OK")
        sys.exit(1 if probs else 0)
    if len(sys.argv) == 4 and sys.argv[1] == "pack":
        print(pack(sys.argv[2], sys.argv[3]))
        sys.exit(0)
    print("usage: msix.py pack <layout> <out.msix> | verify <file.msix>")
    sys.exit(2)
