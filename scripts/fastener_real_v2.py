import hashlib
import io
import json
import sys
import zipfile
from collections import defaultdict
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'data/fastener-real-v2'
ZIP = ROOT / 'data/public-fasteners/Fastener Object Detection.v1i.yolo26.zip'
RUN = ROOT / 'runs/fastener-real-v2'
NAMES = ['hex_bolt', 'phillips_screw', 'hex_nut']


def catalog():
    assert hashlib.sha256(ZIP.read_bytes()).hexdigest() == 'bcec3fd4174d5dac72a95f972f09f0c6f724624ba2c8003b179c63f3dfc2ee1e'
    archive = zipfile.ZipFile(ZIP)
    groups = defaultdict(list)
    for name in sorted(archive.namelist()):
        if '/images/' in name and name.endswith('.jpg'):
            groups[Path(name).name.split('.rf.')[0].lower()].append(name)
    rows = []
    for group, copies in sorted(groups.items()):
        source = min(copies, key=lambda x: (['test','valid','train'].index(x.split('/')[0]), x))
        label = source.replace('/images/', '/labels/')[:-4] + '.txt'
        boxes = []
        for line in archive.read(label).decode().splitlines():
            cls, *coords = map(float, line.split())
            if len(coords) == 4:
                cx, cy, w, h = coords
                bounds = [cx-w/2, cy-h/2, cx+w/2, cy+h/2]
            else:
                bounds = [min(coords[::2]), min(coords[1::2]), max(coords[::2]), max(coords[1::2])]
            boxes.append([int(cls), *bounds])
        priority = 0 if any(b[0] in (2,4) for b in boxes) or any(k in group for k in ('nut','tuerca','bolt','hexagon','phillip')) else 1 if boxes else 2
        rows.append(dict(group=group,source=source,copies=copies,boxes=boxes,priority=priority))
    return archive, sorted(rows,key=lambda r:(r['priority'],r['group']))


def sheets():
    archive,rows=catalog(); DATA.mkdir(parents=True,exist_ok=True)
    (DATA/'catalog.json').write_text(json.dumps(rows,indent=1),encoding='utf8')
    for start in range(0,len(rows),80):
        board=Image.new('RGB',(1000,968),'white'); draw=ImageDraw.Draw(board)
        for pos,row in enumerate(rows[start:start+80]):
            x,y=pos%10*100,pos//10*121
            im=Image.open(io.BytesIO(archive.read(row['source']))).resize((100,100)); board.paste(im,(x,y))
            for _,left,top,right,bottom in row['boxes']:
                draw.rectangle((x+100*left,y+100*top,x+100*right,y+100*bottom),outline='lime')
            draw.text((x,y+100),f"{start+pos} {row['source'][:2]}",fill='black')
        board.save(DATA/f'sheet-{start}.jpg',quality=92)
    print(len(rows),sum(len({s.split('/')[0] for s in r['copies']})>1 for r in rows))


if __name__ == '__main__':
    sheets()
