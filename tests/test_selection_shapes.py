"""Georeferencing and printable closure for shaped, rotated selections."""
import math
import os
import json
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest
import rasterio
import trimesh
from PIL import Image, ImageDraw
from rasterio.transform import from_origin

from dem_cropper.models import LocalRegionSpec
from dem_cropper.raster_service import export_local_region, create_or_load_preview, inspect_dem
from dem_cropper.selection_shapes import (shape_aspect, inside, outline, region_transform,
    region_from_selection, map_points, unmap_points, source_info)
from dem_cropper.stl_job import StlJob, v7_config
from dem_cropper.stl_validation import validate_stl
from dem_cropper.stl_preview import prepare_terrain_preview, compose_preview
import dem_to_hollow_stl_v7 as v7


@pytest.fixture
def lunar(tmp_path):
    path = tmp_path/'source.tif'
    y, x = np.mgrid[:240, :240]
    # A plane plus off-centre hill makes rotation and orientation observable.
    values = (1000 + x*2 + y*3 + 300*np.exp(-((x-130)**2+(y-90)**2)/300)).astype('float32')
    crs = '+proj=stere +lat_0=25 +lon_0=3 +R=1737400 +units=m'
    with rasterio.open(path, 'w', driver='GTiff', width=240, height=240, count=1,
                       dtype='float32', transform=from_origin(-12000,12000,100,100), crs=crs, nodata=-9999) as dst:
        dst.write(values,1)
    return path, values


@pytest.mark.parametrize('shape', ['square','rectangle','circle','hexagon'])
@pytest.mark.parametrize('angle', [0,37,90])
def test_rotated_region_has_exact_frame_and_shape_tags(lunar,tmp_path,shape,angle):
    source, values = lunar
    width = 6000
    height = width/shape_aspect(shape,1.5)
    spec = LocalRegionSpec(3,25,width,height,100,shape,angle)
    target = tmp_path/f'{shape}-{angle}.tif'
    export_local_region(source,target,spec)
    with rasterio.open(target) as dst:
        assert dst.transform.almost_equals(region_transform(spec,dst.width,dst.height))
        centre = dst.transform*(dst.width/2,dst.height/2)
        np.testing.assert_allclose(centre,[0,0],atol=1e-6)
        assert dst.tags()['SELECTION_SHAPE'] == shape
        assert float(dst.tags()['ROTATION_DEG']) == angle
        assert dst.read(1,masked=True).count() == dst.width*dst.height
        # Compare an independently evaluated source plane/hill at one target sample.
        r,c=dst.height//3,dst.width//3
        wx,wy=dst.transform*(c+.5,r+.5)
        sx,sy=(wx+12000)/100-.5,(12000-wy)/100-.5
        expected=1000+sx*2+sy*3+300*np.exp(-((sx-130)**2+(sy-90)**2)/300)
        assert dst.read(1)[r,c] == pytest.approx(expected,abs=2)
    metadata=inspect_dem(target)
    assert metadata.pixel_width > 0
    assert metadata.pixel_height > 0
    info=source_info(target)
    assert info['aspect'] == pytest.approx(width/height)


@pytest.mark.parametrize('shape',['square','rectangle','circle','hexagon'])
def test_shape_mesh_is_closed_and_matches_preview(lunar,tmp_path,shape):
    source,_=lunar
    height=6000/shape_aspect(shape,1.5)
    target=tmp_path/f'{shape}.tif'
    export_local_region(source,target,LocalRegionSpec(3,25,6000,height,150,shape,31))
    job=StlJob(str(target),str(tmp_path/f'{shape}.stl'),model_size_mm=30,
        model_height_mm=30*height/6000,footprint=shape,selection_rotation_deg=31,relief_height_mm=4)
    report=v7.build_solid_dem_stl(v7_config(job))
    check=validate_stl(Path(job.output_stl),(30,job.height_mm))
    assert check['valid'],check
    mesh=trimesh.load_mesh(job.output_stl,process=True)
    assert mesh.is_winding_consistent
    assert len(v7.meaningful_manifold_parts(v7.stl_to_manifold(job.output_stl))[0]) == 1
    assert inside(shape,mesh.vertices[:,0],mesh.vertices[:,1],30,job.height_mm,tolerance=2e-5).all()
    assert len(mesh.faces)>0
    terrain=prepare_terrain_preview(job,tmp_path/'preview')
    result=compose_preview(job,terrain,tmp_path/f'{shape}.jpg')
    with Image.open(result) as im:
        assert im.width/im.height == pytest.approx(30/job.height_mm,rel=.05)
        if shape in ('circle','hexagon'):
            assert max(im.getpixel((0,0))) < 40


def test_map_frame_roundtrip_and_circle_rotation(lunar,tmp_path):
    source,_=lunar
    p=create_or_load_preview(source,preview_width=240,preview_height=240,cache_root=tmp_path/'cache')
    from dem_cropper.coordinates import ImageSelection
    selection=ImageSelection(80,80,160,160)
    spec=region_from_selection(selection,p,'rectangle',37,1.5)
    points=np.array([[0,0],[spec.width_metres,spec.height_metres],[spec.width_metres/2,spec.height_metres/2]])
    np.testing.assert_allclose(unmap_points(spec,p,map_points(spec,p,points)),points,atol=1e-5)
    # A 90 degree clockwise crop maps its top edge to the source's east.
    spec=replace(spec,rotation_deg=90)
    center,top=map_points(spec,p,[(spec.width_metres/2,spec.height_metres/2),(spec.width_metres/2,spec.height_metres)])
    assert top[0]>center[0]
    assert top[1]==pytest.approx(center[1],abs=.01)


def test_missing_data_inside_shape_is_rejected(lunar,tmp_path):
    source,_=lunar
    with rasterio.open(source,'r+') as dst:
        dst.write(np.full((2,2),-9999,dtype='float32'),1,window=rasterio.windows.Window(119,119,2,2))
    with pytest.raises(ValueError,match='missing elevation'):
        export_local_region(source,tmp_path/'missing.tif',LocalRegionSpec(3,25,6000,6000,100,'circle',37))
    assert not (tmp_path/'missing.tif').exists()


@pytest.mark.parametrize('shape',['circle','hexagon'])
def test_logo_and_modular_insert_must_fit_curved_footprint(lunar,tmp_path,shape):
    source,_=lunar
    logo=tmp_path/'logo.png'
    image=Image.new('RGBA',(60,40));ImageDraw.Draw(image).rectangle((2,2,57,37),fill='white');image.save(logo)
    job=StlJob(str(source),str(tmp_path/'logo.stl'),model_size_mm=30,
        model_height_mm=30/shape_aspect(shape),footprint=shape,logo_png=str(logo),
        logo_width_mm=4,logo_x_mm=0,logo_y_mm=0,relief_height_mm=4)
    with pytest.raises(ValueError,match='footprint'):
        job.validate()
    job=replace(job,logo_x_mm=13,logo_y_mm=job.height_mm/2-2,logo_modular=True)
    job.validate()
    v7.build_solid_dem_stl(v7_config(job))
    assert validate_stl(Path(job.output_stl),(30,job.height_mm))['valid']
    assert Path(job.output_stl).with_name('logo_logo_insert.stl').exists()


@pytest.mark.skipif(os.environ.get('RUN_GUI_TESTS') != '1', reason='requires desktop')
def test_shape_tools_rotation_handle_and_parameter_snapshot(lunar,tmp_path):
    from dem_cropper.app import LunarDemCropperApp
    from dem_cropper.preferences import DEFAULTS
    from dem_cropper.coordinates import ImageSelection
    from types import SimpleNamespace
    source,_=lunar
    p=create_or_load_preview(source,preview_width=240,preview_height=240,cache_root=tmp_path/'cache')
    with patch('dem_cropper.app.load_preferences',return_value={**DEFAULTS,'show_welcome':False}),patch('dem_cropper.stl_tab.save_preferences'):
        app=LunarDemCropperApp(initial_source=tmp_path/'missing.tif')
    try:
        app.geometry('1100x720');app.update()
        app.preview=p;app.source_path=source
        app.canvas.set_basemap(p);app.update()
        c=app.canvas;c.selection=ImageSelection(80,80,160,160)
        app._change_selection_shape('正六边形')
        spec=app._region_spec()
        assert spec.width_metres/spec.height_metres == pytest.approx(math.sqrt(3)/2)
        assert c._rotate_point is not None
        root_spec=spec
        start=c._rotate_point
        cx,cy=c.viewport.image_to_screen(120,120)
        c._on_left_press(SimpleNamespace(x=start[0],y=start[1]))
        assert c._edit_mode=='rotate'
        c._on_left_motion(SimpleNamespace(x=cx+100,y=cy,state=0))
        c._on_left_release(SimpleNamespace())
        assert app._selection_angle == pytest.approx(90,abs=.1)
        assert app._region_spec().width_metres == pytest.approx(root_spec.width_metres)
        # Switching shape/angle must not touch the map view or the original DEM.
        oldview=c.viewport
        handles=c._selection_handles()
        logical=handles['se']
        point=c.viewport.image_to_screen(*c._display_points([logical])[0])
        before=c.selection
        c._on_left_press(SimpleNamespace(x=point[0],y=point[1]))
        c._on_left_motion(SimpleNamespace(x=point[0],y=point[1],state=0))
        assert c.selection.left==pytest.approx(before.left,abs=1e-7)
        assert c.selection.bottom==pytest.approx(before.bottom,abs=1e-7)
        c._on_left_release(SimpleNamespace())
        app._change_selection_shape('长方形')
        app.ratio_entry.delete(0,'end');app.ratio_entry.insert(0,'2')
        app._apply_selection_settings()
        assert app._region_spec().width_metres/app._region_spec().height_metres==pytest.approx(2)
        assert c.viewport==oldview
        app.selection_angle_entry.delete(0,'end');app.selection_angle_entry.insert(0,'nan')
        app._apply_selection_settings();app._selection_changed(c.selection)
        assert app.export_button.cget('state')=='disabled'
        app._turn_selection(None)
        assert app._selection_angle==0
        assert app.export_button.cget('state')=='normal'
        # A saved region opened in design must recover shape, size, and direction.
        target=tmp_path/'design.tif'
        export_local_region(source,target,replace(app._region_spec(),rotation_deg=27))
        with patch.object(app.stl_tab,'apply_preview'),patch.object(app.stl_tab,'_save_preferences'):
            app.stl_tab.load_dem(target)
        job=app.stl_tab.current_job()
        assert job.footprint=='rectangle'
        assert job.height_mm==pytest.approx(job.model_size_mm/2)
        assert job.selection_rotation_deg==27
    finally:
        app.destroy()


def test_circle_and_hexagon_reject_nonuniform_scaling(lunar,tmp_path):
    source,_=lunar
    for shape in ('circle','hexagon','square'):
        job=StlJob(str(source),str(tmp_path/'bad.stl'),model_size_mm=30,
            model_height_mm=10,footprint=shape)
        with pytest.raises(ValueError,match='proportions'):
            job.validate()


def test_untagged_anisotropic_raster_is_a_rectangle(lunar):
    source,_=lunar
    with rasterio.open(source,'r+') as dst:
        dst.transform=from_origin(-12000,12000,100,200)
    info=source_info(source)
    assert info['shape']=='rectangle'
    assert info['aspect']==pytest.approx(.5)


def test_source_without_nodata_does_not_invent_zero_terrain(lunar,tmp_path):
    source,_=lunar
    with rasterio.open(source,'r+') as dst:
        dst.nodata=None
    with pytest.raises(ValueError,match='missing elevation'):
        export_local_region(source,tmp_path/'outside.tif',LocalRegionSpec(3,25,60000,60000,500,'circle',23))
    target=tmp_path/'valid.tif'
    export_local_region(source,target,LocalRegionSpec(3,25,6000,6000,100,'square',23))
    with rasterio.open(target) as dst:
        assert np.isnan(dst.nodata)
        assert np.isfinite(dst.read(1)).all()
