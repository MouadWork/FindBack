"""Local object detection (architecture section 8.6, amendment Y1).

Milestones V1 and V2: the interface, the ``NullDetector``, the COCO label mapping, the
YOLOX detector on OpenCV DNN (``onnx_yolox``) and the checksum-verifying factory. No model
file is part of the repository or downloaded. Detection never touches the network.
"""
