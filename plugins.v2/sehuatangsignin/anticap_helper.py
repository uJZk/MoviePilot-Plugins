"""Optional, local AntiCAP suggestions; never submits a captcha."""
import os
import threading
import time
from pathlib import Path
from urllib.parse import quote

try:
    from app.log import logger
except ImportError:
    from app.sdk.logging import logger

_enabled = False
_generation = 0
_generation_lock = threading.RLock()
_models_path = None
_handler = None
_init_lock = threading.Lock()
_infer_lock = threading.Lock()
_model_lock = threading.Lock()
_busy = threading.BoundedSemaphore(1)


def enabled():
    return _enabled


def generation():
    return _generation


def is_current(value):
    return _enabled and value == _generation


def configure(value, models_path):
    global _enabled, _models_path, _generation
    with _generation_lock:
        _generation += 1
        _enabled = bool(value)
        _models_path = Path(models_path)
    if _enabled:
        threading.Thread(target=_prewarm, daemon=True, name="sehuatang-anticap-init").start()


def _get_handler():
    global _handler
    with _init_lock:
        if _handler is None:
            # Ultralytics must never install packages in the MoviePilot host.
            os.environ["YOLO_AUTOINSTALL"] = "False"
            import AntiCAP
            from AntiCAP.utils.manager import ModelManager
            # The upstream constructor downloads all seven models into the Python
            # package. Slide/rotate need none; click uses explicit model paths below.
            manager = ModelManager.__new__(ModelManager)
            manager.models = {}
            manager.charsets = {}
            handler = AntiCAP.Handler.__new__(AntiCAP.Handler)
            handler.manager = manager
            _handler = handler
        return _handler


def _prewarm():
    try:
        handler = _get_handler()
        if not _enabled:
            return
        text_model = _model('[AntiCAP]-Detection_Text-YOLO.pt')
        similarity_model = _model('[AntiCAP]-Siamese-ResNet18.onnx')
        with _infer_lock:
            handler.manager.get_yolo_model(text_model, False)
            handler.manager.get_onnx_session(similarity_model, False)
    except Exception as exc:
        logger.warning(f"[SehuatangCaptcha] AntiCAP 预热失败，请检查 CPU 依赖和模型下载: {exc}")


def _model(name):
    with _model_lock:
        return _download_model(name)


def _download_model(name):
    import requests
    root = _models_path
    root.mkdir(parents=True, exist_ok=True)
    target = root / name
    if target.is_file() and target.stat().st_size:
        return str(target)
    temp = root / (name + '.tmp')
    try:
        with requests.get('https://newark81.vip/AntiCAP-Models/' + quote(name), stream=True, timeout=(5, 15)) as response:
            response.raise_for_status()
            with temp.open('wb') as output:
                for chunk in response.iter_content(65536):
                    output.write(chunk)
        if not temp.stat().st_size:
            raise ValueError('empty model')
        os.replace(temp, target)
    finally:
        temp.unlink(missing_ok=True)
    return str(target)


def _recognize(data):
    handler = _get_handler()
    master, thumb = data.get('master_b64'), data.get('thumb_b64')
    if not master or not thumb:
        raise ValueError('captcha image missing')
    kind = data.get('type')
    if kind == 'slide':
        box = handler.Slider_Match(target_base64=thumb, background_base64=master, simple_target=True)['target']
        if len(box) != 4 or box[2] <= box[0] or box[3] <= box[1]:
            raise ValueError('invalid slide box')
        return int(box[0])
    if kind == 'rotate':
        result = handler.Double_Rotate(inside_base64=thumb, outside_base64=master)
        return round((360 - float(result['raw_angle'])) % 360) % 360
    if kind == 'click':
        result = handler.ClickText_Order(order_img_base64=thumb, target_img_base64=master,
            detectionText_model_path=_model('[AntiCAP]-Detection_Text-YOLO.pt'),
            sim_onnx_model_path=_model('[AntiCAP]-Siamese-ResNet18.onnx'))
        return [[int(x) for x in box] for box in result if len(box) == 4 and box[2] > box[0] and box[3] > box[1]]
    raise ValueError('unsupported captcha type')


def recognize_async(data, callback, expected_generation=None):
    if expected_generation is not None and not is_current(expected_generation):
        return
    if not _enabled or not _busy.acquire(blocking=False):
        with _generation_lock:
            if _enabled and (expected_generation is None or is_current(expected_generation)):
                callback({'state': 'unavailable'})
        return
    generation = expected_generation if expected_generation is not None else _generation
    def run():
        start = time.monotonic()
        try:
            with _infer_lock:
                result = _recognize(data)
            with _generation_lock:
                if is_current(generation):
                    callback({'state': 'ready', 'value': result})
            logger.info(f"[SehuatangCaptcha] AntiCAP 识别完成，耗时 {time.monotonic() - start:.1f}s")
        except Exception as exc:
            logger.warning(f"[SehuatangCaptcha] AntiCAP 识别失败，请手动操作: {exc}")
            with _generation_lock:
                if is_current(generation):
                    callback({'state': 'unavailable'})
        finally:
            _busy.release()
    threading.Thread(target=run, daemon=True, name='sehuatang-anticap').start()
