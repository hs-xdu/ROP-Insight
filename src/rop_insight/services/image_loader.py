"""Bounded image decoding without UI dependencies."""

from pathlib import Path
import hashlib

from PyQt6.QtCore import QFile, QIODevice
from PyQt6.QtGui import QImageReader

from rop_insight.models.image_document import ImageDocument


IMAGE_FORMATS = {
    '.jpg': 'jpeg', '.jpeg': 'jpeg', '.jfif': 'jpeg', '.png': 'png',
    '.bmp': 'bmp', '.tif': 'tiff', '.tiff': 'tiff', '.webp': 'webp',
}
ORIGINAL_EXTENSIONS = {'JPEG': '.jpg', 'PNG': '.png', 'BMP': '.bmp',
                       'TIFF': '.tiff', 'WEBP': '.webp'}
FORMAT_NAMES = 'JPG、JPEG、JFIF、PNG、BMP、TIFF、WebP'
_IMAGE_PATTERNS = [case for suffix in IMAGE_FORMATS for case in ('*'+suffix, '*'+suffix.upper())]
FUNDUS_IMAGE_FILTER = f"眼底图像 ({' '.join(_IMAGE_PATTERNS)});;所有文件 (*)"


class ImageLoadError(ValueError):
    """A user-facing failure to load a supported image."""


class ImageLoader:
    def __init__(self, max_pixels: int = 40_000_000, memory_mb: int = 256):
        self.max_pixels = max_pixels
        # Qt's allocation limit is process-wide. Keep it bounded for all readers.
        QImageReader.setAllocationLimit(memory_mb)

    def load(self, path: str | Path) -> ImageDocument:
        path = Path(path)
        suffix = path.suffix.lower()
        expected = IMAGE_FORMATS.get(suffix)
        if expected is None:
            raise ImageLoadError(f"支持的眼底图像格式：{FORMAT_NAMES}。")
        if not path.is_file():
            raise ImageLoadError("文件不存在或不是普通文件，请重新选择。")
        file = QFile(str(path))
        if not file.open(QIODevice.OpenModeFlag.ReadOnly):
            raise ImageLoadError("无法读取文件，请检查访问权限。")
        try:
            reader = QImageReader(file)
            reader.setDecideFormatFromContent(True)
            actual = bytes(reader.format()).decode("ascii", errors="replace").lower()
            actual = { 'jpg': 'jpeg', 'jfif': 'jpeg', 'tif': 'tiff' }.get(actual, actual)
            if actual not in IMAGE_FORMATS.values():
                raise ImageLoadError("无法识别受支持的图像格式，文件可能损坏。")
            if actual != expected:
                raise ImageLoadError("文件扩展名与实际图像格式不一致。")
            size = reader.size()
            if not size.isValid():
                raise ImageLoadError("无法读取图像尺寸，文件可能已损坏。")
            if size.width() * size.height() > self.max_pixels:
                raise ImageLoadError(f"图像超过 {self.max_pixels:,} 像素的加载上限。")
            if reader.imageCount() > 1:
                raise ImageLoadError("单次分析需要一张静态图像，请先将多页或动画文件另存为单张图像。")
            image = reader.read()
            if image.isNull():
                raise ImageLoadError("图像解码失败，文件可能损坏或超出内存限制。")
            if not file.seek(0):
                raise ImageLoadError("无法读取图像追溯信息。")
            digest = hashlib.sha256()
            while not file.atEnd():
                chunk = file.read(1024 * 1024)
                if not chunk and file.error() != QFile.FileError.NoError:
                    raise ImageLoadError("读取图像追溯信息失败。")
                digest.update(bytes(chunk))
            return ImageDocument(path.resolve(), image, expected.upper(), digest.hexdigest())
        finally:
            file.close()
