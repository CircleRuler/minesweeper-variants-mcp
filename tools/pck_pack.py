import struct, sys, hashlib

ALIGN = 16

def read_pck(path):
    with open(path, 'rb') as f:
        data = f.read()
    assert data[:4] == b'GDPC', data[:4]
    cnt = struct.unpack_from('<I', data, 84)[0]
    off = 88
    ents = []
    for _ in range(cnt):
        plen = struct.unpack_from('<I', data, off)[0]; off += 4
        p = data[off:off + plen].decode('utf-8').rstrip('\x00'); off += plen
        o, s = struct.unpack_from('<QQ', data, off); off += 16
        md5 = data[off:off + 16]; off += 16
        ents.append([p, data[o:o + s], md5])
    return data, ents

def build(header, ents):
    def pathblob(p):
        pb = p.encode('utf-8')
        pad = (-len(pb)) % 4
        return struct.pack('<I', len(pb) + pad) + pb + b'\x00' * pad

    # first pass: compute offsets
    dirlen = sum(len(pathblob(p)) + 32 for p, b, m in ents)
    cur = 88 + dirlen
    offs = []
    for p, b, m in ents:
        cur += (-cur) % ALIGN
        offs.append(cur)
        cur += len(b)
    out = bytearray(header)
    out += struct.pack('<I', len(ents))
    for (p, b, m), o in zip(ents, offs):
        out += pathblob(p)
        out += struct.pack('<Q', o) + struct.pack('<Q', len(b)) + m
    for (p, b, m), o in zip(ents, offs):
        assert len(out) <= o, (len(out), o)
        out += b'\x00' * (o - len(out))
        out += b
    return bytes(out)

def main():
    src, mode = sys.argv[1], sys.argv[2]
    if mode == 'roundtrip':
        data, ents = read_pck(src)
        for p, b, m in ents:
            assert hashlib.md5(b).digest() == m, p
        out = build(data[:84], ents)
        print('identical:', out == data, len(data), len(out))
        if out != data:
            i = next(i for i in range(min(len(out), len(data))) if out[i] != data[i])
            print('first diff at', i)
    elif mode == 'sub':
        outpath = sys.argv[3]
        subs = {}
        for pair in sys.argv[4:]:
            k, v = pair.split('=', 1)
            subs[k] = open(v, 'rb').read()
        data, ents = read_pck(src)
        hit = 0
        existing = {e[0] for e in ents}
        for e in ents:
            if e[0] in subs:
                e[1] = subs[e[0]]
                e[2] = hashlib.md5(e[1]).digest()
                hit += 1
                print('substituted', e[0], '->', len(e[1]), 'bytes')
        # add brand-new files AFTER existing ones (keep original ordering intact,
        # Godot extracts assemblies to disk in directory order and relies on it)
        added = [k for k in subs if k not in existing]
        for k in added:
            ents.append([k, subs[k], hashlib.md5(subs[k]).digest()])
            hit += 1
            print('added', k, '->', len(subs[k]), 'bytes')
        missing = []
        print('hits', hit, '/', len(subs))
        open(outpath, 'wb').write(build(data[:84], ents))
        print('wrote', outpath)

main()
