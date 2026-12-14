import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

# plate_reader/biotek_driver/utils/logger.py -> repo root
_LOG_PATH = Path(__file__).resolve().parents[3] / "web_ui" / "data" / "plate_reader.log"

logger = logging.getLogger("biotek_driver.utils.logger")
logger.setLevel(logging.WARNING)
logger.propagate = False

if not logger.handlers:
    _formatter = logging.Formatter(
        "%(asctime)s - %(levelname)s - %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    try:
        _LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        _file_handler = RotatingFileHandler(
            _LOG_PATH,
            maxBytes=512_000,
            backupCount=2,
            encoding="utf-8",
        )
        _file_handler.setLevel(logging.WARNING)
        _file_handler.setFormatter(_formatter)
        logger.addHandler(_file_handler)
    except OSError:
        pass
    _stream_handler = logging.StreamHandler()
    _stream_handler.setLevel(logging.WARNING)
    _stream_handler.setFormatter(_formatter)
    logger.addHandler(_stream_handler)
