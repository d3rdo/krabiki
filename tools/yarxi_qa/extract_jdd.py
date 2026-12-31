#!/usr/bin/env python3
"""Minimal reader for Jardic .jdd (DMS 0x0404) files.

Based on the public Jardic Pro sources (DMS/DMSFile.h, Record.cpp, Pat.h, DMSFile.cpp).
Extracts record type 1 (dictionary articles) from a .jdd file as JSONL.

Usage: python3 extract_jdd.py FILE.jdd OUT.jsonl
"""
import json
import struct
import sys
import zlib
from collections import Counter

PAGE_SIZE_DEFAULT = 4096


def load_pat(data):
    hdr = struct.unpack_from('<IHHIHHHHIIII', data, 0)
    page0, sig, ver, pagesize, connect, consistent, keylistbase, res1, firstpat, lastdata, lastused, lastalloc = hdr
    assert sig == 0x4346 and ver == 0x0404, (hex(sig), hex(ver))
    pat = {}
    pos = firstpat
    guard = 0
    while pos not in (0, 0xFFFFFFFF) and guard < 10000:
        guard += 1
        pn, psig, valsno, nextpos, startpage = struct.unpack_from('<IHHII', data, pos)
        for j in range(255):
            entry = struct.unpack_from('<IHHII', data, pos + 16 + j * 16)
            pat[startpage + j] = entry
        pos = nextpos
    return pagesize, pat


class Jdd:
    def __init__(self, path):
        self.data = open(path, 'rb').read()
        self.pagesize, self.pat = load_pat(self.data)
        self.cache = {}
        self.page_hdr = struct.unpack_from('<IHHIHHHHIIII', self.data, 0)

    def page(self, n):
        if n in self.cache:
            return self.cache[n]
        pos_, sig, fl, length, free = self.pat.get(n, (0, 0, 0, 0, 0))
        if length == 0:
            self.cache[n] = None
            return None
        raw = self.data[pos_:pos_ + length]
        if len(raw) >= 14 and struct.unpack_from('<I', raw, 6)[0] == 0xFFFFFFFE:
            wlen = struct.unpack_from('<I', raw, 10)[0]
            p = raw[:6] + zlib.decompress(raw[14:14 + wlen])
        else:
            p = raw
        self.cache[n] = p
        return p

    def records(self):
        """Yield (rtype, payload) for every record stored in DA pages."""
        for n in sorted(self.pat):
            p = self.page(n)
            if not p or len(p) < 6:
                continue
            ps = struct.unpack_from('<H', p, 4)[0]
            if ps != 0x4144:  # "DA"
                continue
            off = 6
            while off + 14 <= len(p):
                seglen, reclen, rtype, flags, nxt = struct.unpack_from('<iiBBI', p, off)
                if seglen == 0:
                    break
                if flags & 0x01:  # FIRST segment of a record
                    payload = bytearray(p[off + 14:off + seglen])
                    cf, nx = flags, nxt
                    while not (cf & 0x02):  # not LAST yet -> follow pointer
                        pg, o = nx // self.pagesize, nx % self.pagesize
                        pp = self.page(pg)
                        sgl, srl, rt, fl2, nx2 = struct.unpack_from('<iiBBI', pp, o)
                        payload += pp[o + 14:o + sgl]
                        cf, nx = fl2, nx2
                    yield rtype, bytes(payload)
                off += seglen

    def index_keys(self, index_id):
        """Walk key tree of index `index_id` and return leaf entries."""
        # TKeyState table starts at wKeyListBase (48), 16 bytes each, sequential index slots
        base = self.page_hdr[6]
        no = self.page_hdr[8]  # last used page etc not needed
        first_page = None
        i = 0
        while True:
            iIdRecord, iIdIndex, wNoValues, dwFirstPage = struct.unpack_from('<iiII', self.data, base + i * 16)
            if iIdIndex == index_id and i >= 1:
                first_page, total = dwFirstPage, wNoValues
                break
            i += 1
            if i > 200:
                return [], 0
        out = []

        def walk(page):
            if page in (0, 0xFFFFFFFF):
                return
            p = self.page(page)
            if not p:
                return
            pn, sig, valsno, nxt, prev = struct.unpack_from('<IHHII', p, 0)
            off = 16
            for _ in range(valsno):
                wlen, ptr, cnt = struct.unpack_from('<HII', p, off)
                if sig == 0x304B:  # "K0" leaf
                    out.append((p[off + 10:off + wlen], ptr, cnt))
                else:
                    walk(ptr)
                off += wlen

        walk(first_page)
        return out, total


def decode_articles(path):
    j = Jdd(path)
    arts = []
    others = Counter()
    for rtype, payload in j.records():
        others[rtype] += 1
        if rtype != 1:
            continue
        a1, a2, a3 = struct.unpack_from('<IIH', payload, 0)
        text = payload[10:].decode('utf-16-le', 'replace')
        arts.append({'id': a1, 'seq': a2, 'flags': a3, 'text': text})
    return j, arts, others


if __name__ == '__main__':
    src = sys.argv[1] if len(sys.argv) > 1 else '/tmp/jardic/Jardic.jdd'
    dst = sys.argv[2] if len(sys.argv) > 2 else '/tmp/jardic/jardic_articles.jsonl'
    j, arts, others = decode_articles(src)
    with open(dst, 'w', encoding='utf-8') as f:
        for a in arts:
            f.write(json.dumps(a, ensure_ascii=False) + '\n')
    print('records by type:', dict(others))
    print('articles decoded:', len(arts), 'output:', dst)
    if arts:
        print('sample:', arts[4]['text'][:200])
