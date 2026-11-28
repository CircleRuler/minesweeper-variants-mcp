import struct, sys, os, collections

def parse(path):
    with open(path, 'rb') as f:
        data = f.read()
    assert data[:4] == b'GDPC'
    ver = struct.unpack_from('<IIII', data, 4)
    file_count = struct.unpack_from('<I', data, 84)[0]
    off = 88
    entries = []
    for _ in range(file_count):
        plen = struct.unpack_from('<I', data, off)[0]; off += 4
        p = data[off:off + plen].decode('utf-8', 'replace').rstrip('\x00'); off += plen
        o, s = struct.unpack_from('<QQ', data, off); off += 16
        off += 16
        entries.append((p, o, s))
    return data, ver, entries

def main():
    pck = sys.argv[1]
    data, ver, entries = parse(pck)
    mode = sys.argv[2] if len(sys.argv) > 2 else 'list'
    if mode == 'list':
        pat = sys.argv[3].lower() if len(sys.argv) > 3 else ''
        for p, o, s in entries:
            if pat in p.lower():
                print(f'{s:>10} {p}')
    elif mode == 'cat':
        want = sys.argv[3]
        for p, o, s in entries:
            if p == want:
                n = int(sys.argv[4]) if len(sys.argv) > 4 else s
                sys.stdout.buffer.write(data[o:o + min(s, n)])
                print()
                return
        print('not found:', want)
    elif mode == 'extract':
        outdir = sys.argv[3]
        for p, o, s in entries:
            rel = p.replace('res://', '')
            dst = os.path.join(outdir, rel)
            os.makedirs(os.path.dirname(dst) or outdir, exist_ok=True)
            with open(dst, 'wb') as f:
                f.write(data[o:o + s])
        print('extracted', len(entries), 'files to', outdir)

main()
