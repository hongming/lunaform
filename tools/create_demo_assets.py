"""Generate small synthetic inputs for local development (no lunar data download)."""
from __future__ import annotations
import argparse
from pathlib import Path
import numpy as np
import rasterio
from rasterio.transform import from_origin
from PIL import Image, ImageDraw


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,default=Path('sample_data'))
    args=parser.parse_args()
    args.output.mkdir(parents=True,exist_ok=True)
    y,x=np.mgrid[-1:1:512j,-1:1:512j]
    r=np.sqrt((x-.12)**2+(y+.08)**2)
    terrain=(700*np.exp(-((r-.4)/.08)**2)-250*np.exp(-(r/.3)**2)
             +200*x+100*y+80*np.sin(15*x)*np.cos(12*y)).astype('float32')
    dem=args.output/'synthetic_terrain.tif'
    with rasterio.open(dem,'w',driver='GTiff',width=512,height=512,count=1,dtype='float32',
            crs='+proj=stere +lat_0=0 +lon_0=0 +R=1737400 +units=m +no_defs',
            transform=from_origin(-25600,25600,100,100),nodata=-9999,compress='deflate') as dst:
        dst.write(terrain,1)
        dst.update_tags(DATA_DESCRIPTION='SYNTHETIC DEVELOPMENT FIXTURE; NOT REAL LUNAR ELEVATIONS')
    logo=args.output/'demo_logo.png'
    image=Image.new('RGBA',(256,256),(0,0,0,0));draw=ImageDraw.Draw(image)
    for box in ((40,40,64,208),(40,184,208,208),(128,40,152,208),(128,40,208,64),(128,104,192,128)):
        draw.rectangle(box,fill=(255,255,255,255))
    image.save(logo)
    print(f'Synthetic DEM (not scientific data): {dem}')
    print(f'Transparent silhouette Logo: {logo}')


if __name__=='__main__':
    main()
