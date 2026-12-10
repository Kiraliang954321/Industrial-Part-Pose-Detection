"""Reviewed full-frame annotations, coordinates in the 200x200 review tiles."""
import hashlib
import json
import sys
from collections import Counter

import cv2
import numpy as np

from fastener_real_v2 import DATA, NAMES, ROOT, RUN, catalog

DEST = DATA / 'frozen-v2'
SPEC = '''
train 0 255 23 57 178 142
train 0 258 17 60 196 149
train 0 261 17 40 184 160
val 0 264 7 2 193 198
test 0 265 21 54 86 196 115 5 177 196
test 0 242 42 24 160 188
test 0 246 25 7 151 184
train 1 133 34 53 175 123
train 1 528 41 35 157 154
train 1 529 41 43 154 163
train 1 651 44 62 63 183 64 62 83 183 82 63 101 183 100 63 120 183 119 64 139 183 137 63 157 183
val 1 358 24 76 178 120
val 1 360 14 23 185 186
test 1 787 45 25 140 176
train 2 61 20 9 180 190
train 2 63 7 36 193 157
train 2 191 19 21 180 182
train 2 217 12 20 178 170
train 2 295 34 50 166 159
train 2 612 83 90 114 134
train 2 602 28 63 182 173
train 2 604 76 71 126 127
val 2 60 42 40 157 160
val 2 62 4 43 103 139 104 56 195 131
val 2 292 47 8 169 168
val 2 294 12 52 96 172 97 60 183 198
val 2 614 51 52 160 143
test 2 71 36 56 164 146
test 2 72 33 52 164 146
test 2 229 21 15 182 188
test 2 231 48 21 156 180
test 2 238 19 66 101 175 104 36 190 168
test 2 620 32 28 60 62 76 48 103 81 62 77 88 108
test 2 623 86 102 104 127
test 2 625 102 40 122 67 136 45 159 73 59 88 81 115 139 110 161 137 117 128 140 154
'''


def digest(data):
    return hashlib.sha256(data).hexdigest()


def phash(data):
    gray = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_GRAYSCALE)
    low = cv2.dct(cv2.resize(gray, (32, 32), interpolation=cv2.INTER_AREA).astype('float32'))[:8, :8]
    return int.from_bytes(np.packbits(low > np.median(low)).tobytes(), 'big')


def prepare():
    archive, rows = catalog()
    test = {name: phash(archive.read(name)) for row in rows for name in row['copies'] if name.startswith('test/')}
    retained, skipped = [], []
    for line in sorted(SPEC.strip().splitlines(), key=lambda s: ['test','val','train'].index(s.split()[0])):
        split, cls, idx, *points = line.split(); row = rows[int(idx)]
        img = archive.read(row['source']); sig = phash(img)
        conflict = [name for name, other in test.items() if split != 'test' and (sig ^ other).bit_count() <= 8]
        conflict += [r['source'] for r in retained if split != r['split'] and (sig ^ r['phash']).bit_count() <= 8]
        if conflict:
            skipped.append([idx, conflict]); continue
        xyxy = np.array(points, dtype=int).reshape(-1, 4)
        label = ''.join(f'{cls} {(left+right)/400:.6f} {(top+bottom)/400:.6f} {(right-left)/200:.6f} {(bottom-top)/200:.6f}\n' for left,top,right,bottom in xyxy).encode()
        src_label = row['source'].replace('/images/', '/labels/')[:-4]+'.txt'
        retained.append(dict(**row, id=idx, split=split, phash=sig, cls=int(cls), review_xyxy=xyxy.tolist(), image_sha=digest(img), original_label_sha=digest(archive.read(src_label)), label_sha=digest(label), evidence=['external hex head and shank','visible cross recess','external hex body with central bore'][int(cls)], label=label.decode()))
    counts = Counter((r['split'],r['cls']) for r in retained); assert len(counts)==9, counts
    DEST.mkdir(exist_ok=False)
    for row in retained:
        for folder,ext,body in [('images','jpg',archive.read(row['source'])),('labels','txt',row['label'].encode())]:
            directory = DEST/folder/row['split']; directory.mkdir(parents=True,exist_ok=True)
            (directory/f"{row['id']}.{ext}").write_bytes(body)
    (DEST/'audit.json').write_text(json.dumps(dict(kept=retained, quarantined=skipped),indent=2),encoding='utf8')
    (DEST/'data.yaml').write_text(f'path: {DEST.as_posix()}\ntrain: images/train\nval: images/val\ntest: images/test\nnames: {NAMES}\n',encoding='utf8')
    print(counts, 'excluded', skipped)


def train():
    from ultralytics import YOLO
    for name,epochs in [('smoke',1),('formal',20)]:
        assert not (RUN/name).exists()
        YOLO(ROOT/'weights/yolo26n.pt').train(data=str(DEST/'data.yaml'), imgsz=640, batch=8, workers=0, device=0, epochs=epochs, project=str(RUN),name=name, seed=42, amp=False, plots=False, mosaic=0, optimizer='AdamW',lr0=.001)


if __name__ == '__main__':
    {'prepare':prepare,'train':train}[sys.argv[1]]()
