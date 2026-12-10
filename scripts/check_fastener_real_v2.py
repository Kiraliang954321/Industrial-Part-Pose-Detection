"""Frozen development test and CPU export checks for fastener v2."""
import argparse
import json
from pathlib import Path

import cv2
import numpy as np
import torch
from torchvision.ops import box_iou
from ultralytics import YOLO
from ultralytics.utils.nms import non_max_suppression

from train_fastener_real_v2 import DEST, NAMES, ROOT, RUN, digest

BEST = RUN / 'formal/weights/best.pt'
OLD = ROOT / 'runs/fastener-edge/proxy-v1/weights/best.pt'


def audit():
    manifest = DEST / 'audit.json'
    assert digest(manifest.read_bytes()) == '1372054a28bfe1cf52abc8a1a44907ae2eae5da4636c238611d48d2a6884fda6'
    rows = json.loads(manifest.read_text())['kept']
    assert len({row['group'] for row in rows}) == len(rows)
    for row in rows:
        for folder, ext, key in [('images', 'jpg', 'image_sha'), ('labels', 'txt', 'label_sha')]:
            path = DEST / folder / row['split'] / (row['id'] + '.' + ext)
            assert digest(path.read_bytes()) == row[key]
    return rows


def evaluate():
    rows = audit()
    for name, path in [('real', BEST), ('proxy', OLD)]:
        model = YOLO(path)
        assert list(model.names.values()) == (NAMES if name == 'real' else ['hex_bolt', 'phillips_pan_head_screw', 'hex_nut'])
        metrics = model.val(data=str(DEST/'data.yaml'), split='test', end2end=False, imgsz=640, device=0, batch=8, workers=0, conf=.001, iou=.7, plots=False, project=str(RUN), name='test-'+name)
        output = Path(metrics.save_dir)
        output.mkdir(exist_ok=True, parents=True)
        summary = np.zeros((3, 3), dtype=int)
        details = []
        for row in rows:
            if row['split'] != 'test':
                continue
            stem = row['id']
            image = DEST/'images/test'/(stem+'.jpg')
            result = model.predict(image, device=0, end2end=False, imgsz=640, conf=.25, iou=.7, verbose=False)[0]
            height, width = result.orig_shape
            truth = torch.tensor(row['review_xyxy']).float() * torch.tensor([width,height,width,height])/200
            remaining = set(range(len(truth)))
            predictions = []
            for box in sorted(result.boxes.cpu(), key=lambda box: -float(box.conf.item())):
                cls = int(box.cls.item())
                hits = [(float(box_iou(box.xyxy, truth[index:index+1]).item()), index) for index in sorted(remaining) if row['cls']==cls]
                overlap, index = max(hits, default=(0, -1))
                hit = overlap >= .5
                if hit:
                    remaining.remove(index)
                summary[cls, 0 if hit else 1] += 1
                predictions.append(dict(cls=cls, score=box.conf.item(), xyxy=box.xyxy.tolist()[0], match=index if hit else None))
            summary[row['cls'],2] += len(remaining)
            details.append(dict(id=stem, cls=row['cls'], gt=truth.tolist(), predictions=predictions, missed=sorted(remaining)))
            canvas = result.plot()
            for left, top, right, bottom in truth.int().tolist():
                cv2.rectangle(canvas,(left,top),(right,bottom),(255,0,255),2)
            assert cv2.imwrite(str(output/(stem+'.jpg')),canvas)
        report = dict(names=NAMES, tp_fp_fn=summary.tolist(), ap_class=metrics.box.ap_class_index.tolist(), ap50=metrics.box.ap50.tolist(), ap=metrics.box.ap.tolist(), images=details)
        (output/'report.json').write_text(json.dumps(report,indent=2),encoding='utf8')
        print(name, summary.tolist(), report['ap50'], report['ap'])


def export():
    path = BEST.with_suffix('.onnx')
    if path.exists():
        raise FileExistsError(path)
    YOLO(BEST).export(format='onnx',imgsz=640,batch=1,dynamic=False,simplify=False,end2end=False,nms=False,opset=17,device='cpu',half=False)


def parity():
    import onnx
    import onnxruntime as ort
    path = BEST.with_suffix('.onnx')
    onnx.checker.check_model(str(path))
    options = ort.SessionOptions()
    options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_DISABLE_ALL
    session = ort.InferenceSession(str(path), options, providers=['CPUExecutionProvider'])
    torch.backends.mkldnn.enabled = False
    net = YOLO(BEST).model.float().eval()
    net.end2end = False
    net = net.fuse(imgsz=[640,640]); net.model[-1].export = True; net.model[-1].format = 'onnx'
    records = []
    for image in sorted((DEST/'images/val').glob('*.jpg')):
        pixels = cv2.imread(str(image)); assert pixels.shape == (640,640,3)
        tensor = np.ascontiguousarray(pixels[:,:,::-1].transpose(2,0,1)[None],dtype=np.float32)/255
        with torch.inference_mode():
            reference = net(torch.from_numpy(tensor)).numpy()
        actual, = session.run(None, {session.get_inputs()[0].name:tensor})
        assert actual.shape == reference.shape == (1,7,8400)
        np.testing.assert_allclose(actual[:,:4],reference[:,:4],rtol=1e-5,atol=.01)
        np.testing.assert_allclose(actual[:,4:],reference[:,4:],rtol=1e-5,atol=1e-5)
        counts = {}
        for cutoff in [.25,.001]:
            left,right = [non_max_suppression(torch.from_numpy(raw.copy()),conf_thres=cutoff,iou_thres=.7,nc=3)[0].numpy() for raw in (reference,actual)]
            assert left.shape == right.shape
            if len(left):
                from scipy.optimize import linear_sum_assignment
                cost = np.abs(left[:,None,:4]-right[None,:,:4]).max(2) + (left[:,None,5]!=right[None,:,5])*1e5
                idx, match = linear_sum_assignment(cost)
                np.testing.assert_array_equal(left[idx,5],right[match,5]); np.testing.assert_allclose(left[idx,:4],right[match,:4],atol=.02,rtol=1e-5); np.testing.assert_allclose(left[idx,4],right[match,4],atol=1e-5)
            counts[cutoff] = len(left)
        error = np.abs(reference-actual)
        records.append([image.name,float(error[:,:4].max()),float(error[:,4:].max()),counts])
    assert sum(row[3][.001] for row in records)>0
    (RUN/'parity.json').write_text(json.dumps(records,indent=2),encoding='utf8')
    print(records, digest(path.read_bytes()))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(); parser.add_argument('stage',choices=['evaluate','export','parity'])
    globals()[parser.parse_args().stage]()
