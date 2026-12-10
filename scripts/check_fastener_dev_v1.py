"""Offline evaluation or static ONNX export of the independently trained proxy model."""
import argparse
import json
from collections import Counter
from pathlib import Path

import cv2
import numpy as np
import torch
from ultralytics import YOLO

from fastener_dev_v1 import DATA, NAMES, RUN, sha

BEST = RUN / 'proxy-v1/weights/best.pt'


def audit():
    rows = json.loads((DATA / 'manifest.json').read_text(encoding='utf8'))
    assert len({row['group'] for row in rows}) == len({row['sha256'] for row in rows}) == len(rows)
    counts = Counter()
    for row in rows:
        image = Path(row['image'])
        label = DATA / 'labels' / row['split'] / (image.stem + '.txt')
        assert sha(image) == row['sha256'] and sha(label) == row['label_sha256']
        counts.update((row['split'], box[0]) for box in row['boxes'])
    print('instances:', sorted(counts.items()))


def evaluate():
    audit()
    model = YOLO(BEST)
    assert list(model.names.values()) == NAMES
    for mode in [True, False]:
        metrics = model.val(data=str(DATA / 'data.yaml'), split='test', end2end=mode,
                            imgsz=640, batch=8, workers=0, device=0, conf=.001, iou=.7,
                            plots=False, project=str(RUN.resolve()), name=f'test-{mode}')
        print('metrics', mode, metrics.box.all_ap.tolist())
        if not mode:
            for image in sorted((DATA / 'images/test').glob('*.png')):
                labels = np.loadtxt(DATA / 'labels/test' / (image.stem + '.txt'), ndmin=2)
                pred = model.predict(image, end2end=False, imgsz=640, conf=.25, iou=.7, verbose=False)[0].boxes
                available = set(range(len(labels)))
                for cls, box in zip(pred.cls.tolist(), pred.xyxyn.cpu().numpy()):
                    matches = []
                    for idx in available:
                        kind, cx, cy, width, height = labels[idx]
                        if kind != cls:
                            continue
                        low = np.array([cx-width/2, cy-height/2]); high = low + [width, height]
                        overlap = np.maximum(0, np.minimum(high, box[2:])-np.maximum(low, box[:2])).prod()
                        matches.append((overlap/(width*height + np.prod(box[2:]-box[:2])-overlap), idx))
                    if matches and max(matches)[0] >= .5:
                        available.remove(max(matches)[1])
                    else:
                        print('FP', image.stem, NAMES[int(cls)])
                for idx in sorted(available):
                    print('FN', image.stem, NAMES[int(labels[idx, 0])])


def export():
    import onnx
    import onnxruntime as ort

    if BEST.with_suffix('.onnx').exists():
        raise FileExistsError(BEST.with_suffix('.onnx'))
    path = YOLO(BEST).export(format='onnx', imgsz=640, batch=1, dynamic=False, simplify=False,
                            end2end=False, nms=False, opset=17, device='cpu')
    parity(path)


def parity(path=None):
    import onnx
    import onnxruntime as ort

    path = str(path or BEST.with_suffix('.onnx'))
    onnx.checker.check_model(path)
    options = ort.SessionOptions()
    options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_DISABLE_ALL
    session = ort.InferenceSession(path, options, providers=['CPUExecutionProvider'])
    torch.backends.mkldnn.enabled = False
    net = YOLO(BEST).model.float().eval()
    net.end2end = False
    net = net.fuse(imgsz=[640, 640])
    head = net.model[-1]; head.export = True; head.format = 'onnx'
    for image in sorted((DATA / 'images/val').glob('*.png'))[:3]:
        pixels = cv2.resize(cv2.imread(str(image)), (640, 640))[:, :, ::-1]
        tensor = np.ascontiguousarray(pixels.transpose(2, 0, 1)[None], dtype=np.float32)/255
        with torch.inference_mode():
            reference = net(torch.from_numpy(tensor)).numpy()
        actual, = session.run(None, {session.get_inputs()[0].name: tensor})
        assert actual.shape == reference.shape == (1, 7, 8400)
        np.testing.assert_allclose(actual[:, :4], reference[:, :4], atol=.01, rtol=1e-5)
        np.testing.assert_allclose(actual[:, 4:], reference[:, 4:], atol=1e-5, rtol=1e-5)
        error = np.abs(actual-reference)
        print('parity', image.name, actual.shape, error[:, :4].max(), error[:, 4:].max())
    print('onnx sha256', sha(Path(path)))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    stages = {'evaluate': evaluate, 'export': export, 'parity': parity}
    parser.add_argument('stage', choices=stages)
    stages[parser.parse_args().stage]()
