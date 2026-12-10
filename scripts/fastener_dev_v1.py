"""Offline procedural detection baseline. All lengths below are arbitrary pixels."""
import argparse
import hashlib
import json
from pathlib import Path

import cv2
import numpy as np

DATA = Path('data/fastener-development-v1')
RUN = Path('runs/fastener-edge')
NAMES = ['hex_bolt', 'phillips_pan_head_screw', 'hex_nut']


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def sprite(kind, rng):
    tile = np.zeros((128, 128, 4), np.uint8)
    metal = int(rng.integers(105, 211))
    def color(delta):
        level = int(np.clip(metal + delta, 20, 245)); return (level, level, level, 255)
    def hexagon(cx, cy, rx, ry, delta):
        angles = np.arange(6) * np.pi / 3
        points = np.column_stack((cx + rx*np.cos(angles), cy + ry*np.sin(angles))).astype('int32')
        cv2.fillPoly(tile, [points], color(delta))
    if kind == 2:
        rise = int(rng.integers(4, 13)); height = int(rng.integers(14, 26))
        hexagon(64, 64+rise, 29, height, -40); hexagon(64, 64, 29, height, 12)
        cv2.ellipse(tile, (64,64), (13,height//2), 0,0,360,color(-60),-1)
        cv2.ellipse(tile, (64,66), (10,max(2,height//2-3)),0,0,360,(0,0,0,0),-1)
    else:
        tip=int(rng.integers(82,110)); cv2.rectangle(tile,(49,56),(tip,71),color(-19),-1)
        for pos in range(51,tip-3,5): cv2.line(tile,(pos,70),(pos+4,56),color(20),2)
        if kind == 0:
            hexagon(50,64,12,20,-39); hexagon(43,64,12,20,8)
        else:
            cv2.ellipse(tile,(48,64),(11,22),0,0,360,color(-35),-1)
            cv2.ellipse(tile,(44,64),(12,21),0,0,360,color(8),-1)
            cv2.ellipse(tile,(41,64),(8,16),0,0,360,color(19),-1)
            cv2.line(tile,(36,64),(46,64),color(-65),3); cv2.line(tile,(41,56),(41,72),color(-65),3)
    transform=cv2.getRotationMatrix2D((64,64),rng.uniform(0,360),rng.uniform(.65,1.14))
    return cv2.warpAffine(tile,transform,(128,128),flags=cv2.INTER_NEAREST)


def prepare():
    DATA.mkdir(exist_ok=False); manifest=[]; seen=set(); samples=[]
    for split,start,count in [('train',1000,160),('val',2000,36),('test',3000,36)]:
        for folder in ['images','labels']: (DATA/folder/split).mkdir(parents=True)
        for seed in range(start,start+count):
            rng=np.random.default_rng(seed); size=384
            bg=cv2.resize(rng.normal(rng.uniform(45,185),22,(6,6)),(size,size),interpolation=cv2.INTER_CUBIC)
            image=cv2.cvtColor(np.uint8(np.clip(bg+rng.normal(0,4,bg.shape),0,255)),cv2.COLOR_GRAY2BGR)
            labels=[]; boxes=[]
            for cell in rng.permutation(4)[:rng.integers(1,5)]:
                kind=int(rng.integers(3)); tile=sprite(kind,rng); mask=tile[:,:,3]>0
                left=int(cell%2*192+rng.integers(0,64)); top=int(cell//2*192+rng.integers(0,64)); image[top:top+128,left:left+128][mask]=tile[:,:,:3][mask]
                xx,yy,ww,hh=cv2.boundingRect(tile[:,:,3]); xx+=left; yy+=top; boxes.append([kind,xx,yy,ww,hh]); labels.append(f'{kind} {(xx+ww/2)/size:.7f} {(yy+hh/2)/size:.7f} {ww/size:.7f} {hh/size:.7f}')
            path=DATA/'images'/split/f'{seed}.png'; assert cv2.imwrite(str(path),image)
            label=DATA/'labels'/split/f'{seed}.txt'; label.write_text('\n'.join(labels)+'\n',encoding='utf8'); signature=sha(path); assert signature not in seen; seen.add(signature)
            manifest.append(dict(domain='procedural_v1',group=seed,split=split,image=path.as_posix(),sha256=signature,label_sha256=sha(label),boxes=boxes))
            if seed<start+3:
                for kind,xx,yy,ww,hh in boxes:
                    cv2.rectangle(image,(xx,yy),(xx+ww-1,yy+hh-1),(40,220,40),1); cv2.putText(image,str(kind),(xx,yy-3),0,.5,(20,220,40),1)
                samples.append(cv2.resize(image,(224,224)))
    cv2.imwrite(str(DATA/'audit.jpg'),np.vstack([np.hstack(samples[i:i+3]) for i in (0,3,6)])); (DATA/'manifest.json').write_text(json.dumps(manifest),encoding='utf8'); (DATA/'data.yaml').write_text(f'path: {DATA.resolve().as_posix()}\ntrain: images/train\nval: images/val\ntest: images/test\nnames: {json.dumps(NAMES)}\n',encoding='utf8')


def train():
    from ultralytics import YOLO
    for name,epochs,fraction in [('smoke-v1',1,.08),('proxy-v1',12,1.)]:
        if (RUN/name).exists(): raise FileExistsError(RUN/name)
        model=YOLO('weights/yolo26n.pt'); model.train(data=str(DATA/'data.yaml'),project=str(RUN.resolve()),name=name,epochs=epochs,fraction=fraction,imgsz=640,batch=8,workers=0,device=0,amp=False,plots=False,mosaic=0,seed=714)


if __name__=='__main__':
    parser=argparse.ArgumentParser(); parser.add_argument('stage',choices=['prepare','train']); args=parser.parse_args(); (prepare if args.stage=='prepare' else train)()
