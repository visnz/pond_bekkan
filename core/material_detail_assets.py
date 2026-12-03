"""细节资产目录只读索引；JSON内容和贴图用途由Shader Agent判断。"""
from pathlib import Path

IMAGE_EXTENSIONS = {'.png', '.jpg', '.jpeg', '.exr', '.tif', '.tiff', '.tga', '.bmp', '.webp', '.hdr'}


def catalog(directory, image_prefix=''):
    root = Path(directory).expanduser().resolve()
    if not root.is_dir():
        raise ValueError('请选择有效的贴图资产目录')
    images, metadata = [], []
    for path in sorted(root.rglob('*')):
        if not path.is_file():
            continue
        if path.suffix.lower() in IMAGE_EXTENSIONS and path.name.casefold().startswith(image_prefix.casefold()):
            images.append({'path': str(path), 'relative_path': str(path.relative_to(root)), 'name': path.name})
        elif path.suffix.lower() == '.json':
            metadata.append(str(path))
    return {'root': str(root), 'images': images, 'json_files': metadata}
