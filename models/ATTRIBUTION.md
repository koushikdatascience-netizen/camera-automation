# Evergreen local safety models

The review EXE can bundle these pretrained weights when the files are present:

| File | Source model | Model classes | Published validation |
| --- | --- | --- | --- |
| `fire_smoke_yolo26s.pt` | [Beehzod/yolov26-fire-smoke-detection](https://huggingface.co/Beehzod/yolov26-fire-smoke-detection) | Fire, smoke | Model card reports mAP50 0.918, precision 0.917, recall 0.896 |
| `cigarette_yolo11m.pt` | [Beehzod/best_smoke_cigarette-detection](https://huggingface.co/Beehzod/best_smoke_cigarette-detection) | Cigarette | Model card reports mAP50 0.790, precision 0.820, recall 0.765 |
| `inr_currency_yolov8n.pt` | [Rathnavelu/indian-currency-cnn-yolo](https://huggingface.co/Rathnavelu/indian-currency-cnn-yolo) | Indian rupee notes: ₹10, ₹20, ₹50, ₹100, ₹200, ₹500, ₹2000 | Publisher reports mAP50 0.983; 420-image dataset and pseudo-generated boxes |

The fire/smoke checkpoint is labeled CC BY 4.0 by its publisher. The cigarette checkpoint is labeled MIT by its publisher. Both model cards say the training dataset may have separate terms; check those dataset terms before redistribution outside the manager-review EXE. The listed metrics are publisher-reported and have not been independently reproduced on Evergreen camera footage.

The smoking-item checkpoint was trained for cigarettes, not bidis. Evergreen labels detections as cigarette/bidi-like items for review, but bidi-specific performance is not established. Camera footage with small or occluded items can be missed. Review alerts before acting on them.

The Indian rupee checkpoint is published under Apache 2.0. Its small training set and pseudo-generated detection boxes mean published metrics may not reflect store-camera results. It detects visible notes; drawer-to-pocket tracking is not implemented.

To include the weights in `Evergreen.exe`, place the files above in this folder before running `packaging/windows/build_windows.ps1`. The weights remain excluded from Git by the repository's `*.pt` ignore rule.
