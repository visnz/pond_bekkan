"""只采样少量RGB，灰度高度图与切线法线分别解码。"""
import math


def decoder(image, mode='AUTO'):
    if mode in {'BUMP', 'NORMAL_MAP'}:
        return mode
    if image is None:
        return 'NORMAL_MAP'  # 尚未载入的资产，添加时载入后重新判定。
    width, height = image.size
    if width < 1 or height < 1 or image.source not in {'FILE','GENERATED'}:
        raise ValueError('无法读取候选法线/高度图片，请选择普通单张图片')
    components = len(image.pixels) // (width*height)
    if components < 3:
        return 'BUMP'
    samples = []
    for y in range(8):
        for x in range(8):
            px, py = min(width-1,int((x+.5)*width/8)), min(height-1,int((y+.5)*height/8))
            index = (py*width+px)*components
            rgb = tuple(image.pixels[index:index+3])
            if all(math.isfinite(v) for v in rgb):
                samples.append(rgb)
    if samples:
        if sum(max(rgb)-min(rgb) <= .025 for rgb in samples)/len(samples) >= .95:
            return 'BUMP'
        normals = sum(.45 <= b <= 1.05 and .7 <= math.sqrt(
            (2*r-1)**2+(2*g-1)**2+(2*b-1)**2) <= 1.3 for r,g,b in samples)/len(samples)
        means = [sum(rgb[i] for rgb in samples)/len(samples) for i in range(3)]
        if normals >= .8 and means[2] > max(means[:2])+.05:
            return 'NORMAL_MAP'
    raise ValueError('无法确定候选图是高度还是法线，请在材质细化设置的「法线图类型」中指定')
