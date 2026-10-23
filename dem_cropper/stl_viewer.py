"""Lightweight software-rendered STL viewer embedded in a Tk canvas."""

from __future__ import annotations

import math
import queue
import threading
from pathlib import Path
from typing import Callable

import customtkinter as ctk
import numpy as np
import trimesh
from PIL import Image, ImageDraw, ImageTk


# Meshes are centered and normalized to a maximum dimension of one. This
# camera stays outside their bounding sphere for every supported rotation.
CAMERA_DISTANCE = 2.5


def project_vertices(
    vertices: np.ndarray, width: int, height: int, zoom: float,
    pan_x: float, pan_y: float,
) -> np.ndarray:
    """Project camera-aligned vertices; positive Z points toward the camera."""
    depth = CAMERA_DISTANCE - vertices[..., 2]
    pixels = vertices[..., :2] * (
        min(width, height) * zoom * CAMERA_DISTANCE / depth[..., None]
    )
    pixels[..., 0] += width / 2 + pan_x
    pixels[..., 1] = height / 2 + pan_y - pixels[..., 1]
    return pixels


def display_faces(mesh: trimesh.Trimesh, limit: int = 18000) -> np.ndarray:
    """Return a connected, vertex-clustered display mesh."""
    triangles = np.asarray(mesh.triangles, dtype=np.float32)
    if len(triangles) <= limit:
        return triangles
    vertices = triangles.reshape(-1, 3)
    extent = max(float(np.ptp(vertices, axis=0).max()), 1e-9)
    # Increase the clustering cell until the rebuilt surface is compact enough.
    cell = extent / 360.0
    result = triangles
    for _ in range(24):
        keys = np.floor((vertices - vertices.min(axis=0)) / cell).astype(np.int32)
        _, inverse = np.unique(keys, axis=0, return_inverse=True)
        count = np.bincount(inverse)
        clustered = np.column_stack([
            np.bincount(inverse, weights=vertices[:, axis]) / count for axis in range(3)
        ]).astype(np.float32)
        faces = inverse.reshape(-1, 3)
        valid = (faces[:, 0] != faces[:, 1]) & (faces[:, 1] != faces[:, 2]) & (faces[:, 0] != faces[:, 2])
        faces = faces[valid]
        # Remove coincident triangles while retaining the original winding.
        _, unique = np.unique(np.sort(faces, axis=1), axis=0, return_index=True)
        result = clustered[faces[np.sort(unique)]]
        if len(result) <= limit:
            break
        cell *= 1.32
    return result


class StlViewer(ctk.CTkFrame):
    def __init__(self, master, status_callback: Callable[[str], None] | None = None, **kwargs):
        super().__init__(master, corner_radius=0, fg_color="#101216", **kwargs)
        self.canvas = ctk.CTkCanvas(self, background="#101216", highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        self._triangles: np.ndarray | None = None
        self._detail_triangles: np.ndarray | None = None
        self._full_triangles: np.ndarray | None = None
        self._photo = None
        self._status_callback = status_callback
        self._load_version = 0
        self._load_results = queue.Queue()
        self.after(100, self._poll_load)
        self._render_version = 0
        self._full_rendering = False
        self._render_results: queue.Queue[tuple[int, Image.Image | Exception]] = queue.Queue()
        self.pitch, self.yaw, self.zoom = -55.0, -35.0, 0.84
        self.pan_x = self.pan_y = 0.0
        self._drag = None
        self._detail_after = None
        self.canvas.bind("<Configure>", self._configured)
        self.canvas.bind("<ButtonPress-1>", lambda e: self._start(e, "rotate"))
        self.canvas.bind("<B1-Motion>", self._move)
        self.canvas.bind("<ButtonRelease-1>", lambda _e: self._schedule_detail())
        self.canvas.bind("<ButtonPress-2>", lambda e: self._start(e, "pan"))
        self.canvas.bind("<B2-Motion>", self._move)
        self.canvas.bind("<ButtonRelease-2>", lambda _e: self._schedule_detail())
        self.canvas.bind("<ButtonPress-3>", lambda e: self._start(e, "pan"))
        self.canvas.bind("<B3-Motion>", self._move)
        self.canvas.bind("<ButtonRelease-3>", lambda _e: self._schedule_detail())
        self.canvas.bind("<MouseWheel>", self._wheel)
        self.after(100, self._poll_full_render)

    def load(self, path: Path | list[Path] | tuple[Path, ...]) -> None:
        paths = [path] if isinstance(path, Path) else list(path)
        self._load_version += 1
        self._invalidate_full_render()
        self._triangles = self._detail_triangles = self._full_triangles = None
        self.canvas.delete("all")
        self._emit_status("loading")
        threading.Thread(target=self._load_worker, args=(self._load_version, paths), daemon=True).start()

    @staticmethod
    def prepare_meshes(paths):
        meshes = []
        for item in paths:
            loaded_item = trimesh.load_mesh(item, process=False)
            if isinstance(loaded_item, trimesh.Scene):
                meshes.extend(loaded_item.geometry.values())
            else:
                meshes.append(loaded_item)
        loaded = trimesh.util.concatenate(meshes) if len(meshes) > 1 else meshes[0]
        triangles = display_faces(loaded, limit=10000)
        detail_triangles = display_faces(loaded, limit=45000)
        center = (loaded.bounds[0] + loaded.bounds[1]) / 2
        scale = max(float(np.ptp(loaded.bounds, axis=0).max()), 1e-9)
        triangles_view = (triangles - center) / scale
        detail_view = (detail_triangles - center) / scale
        full_view = (np.asarray(loaded.triangles, dtype=np.float32) - center) / scale
        return triangles_view, detail_view, full_view

    def _load_worker(self, version, paths) -> None:
        try:
            result = self.prepare_meshes(paths)
        except Exception as error:
            result = error
        self._load_results.put((version, result))

    def _poll_load(self) -> None:
        try:
            while True:
                version, result = self._load_results.get_nowait()
                if version != self._load_version:
                    continue
                if isinstance(result, Exception):
                    self._emit_status("load_error")
                    continue
                self._triangles, self._detail_triangles, self._full_triangles = result
                self.reset_view()
                self._emit_status("preview")
        except queue.Empty:
            pass
        if self.winfo_exists():
            self.after(100, self._poll_load)

    def reset_view(self) -> None:
        self._invalidate_full_render()
        # Negative pitch presents the terrain/top surface toward the viewer.
        self.pitch, self.yaw, self.zoom = -55.0, -35.0, 0.84
        self.pan_x = self.pan_y = 0.0
        self.render(detail=True)

    def set_top_view(self) -> None:
        self._invalidate_full_render()
        self.pitch, self.yaw = 0.0, 0.0
        self.render(detail=True)

    def _configured(self, _event) -> None:
        self._invalidate_full_render()
        self._schedule_detail()

    def _start(self, event, mode: str) -> None:
        self._cancel_detail()
        self._invalidate_full_render()
        self._drag = (event.x, event.y, mode)

    def _move(self, event) -> None:
        if self._drag is None:
            return
        x, y, mode = self._drag
        if mode == "rotate":
            self.yaw += (event.x - x) * 0.55
            self.pitch = max(-89, min(89, self.pitch + (event.y - y) * 0.55))
        else:
            self.pan_x += event.x - x
            self.pan_y += event.y - y
        self._drag = (event.x, event.y, mode)
        self.render(detail=False)

    def _wheel(self, event) -> None:
        self._invalidate_full_render()
        self.zoom = max(0.2, min(3.5, self.zoom * (1.1 if event.delta > 0 else 0.9)))
        self.render(detail=False)
        self._schedule_detail()

    def _cancel_detail(self) -> None:
        if self._detail_after is not None:
            self.after_cancel(self._detail_after)
            self._detail_after = None

    def _schedule_detail(self) -> None:
        self._cancel_detail()
        self._detail_after = self.after(180, lambda: self.render(detail=True))

    def _invalidate_full_render(self) -> None:
        self._render_version += 1
        if self._full_rendering:
            self._full_rendering = False
            self._emit_status("preview")

    def _emit_status(self, state: str) -> None:
        if self._status_callback is not None:
            self._status_callback(state)

    def request_full_render(self) -> bool:
        if self._full_triangles is None or self._full_rendering:
            return False
        self._cancel_detail()
        self._render_version += 1
        version = self._render_version
        self._full_rendering = True
        snapshot = (
            self._full_triangles, max(2, self.canvas.winfo_width()), max(2, self.canvas.winfo_height()),
            self.pitch, self.yaw, self.zoom, self.pan_x, self.pan_y,
        )
        self._emit_status("rendering")
        threading.Thread(target=self._full_render_worker, args=(version, snapshot), daemon=True).start()
        return True

    def _full_render_worker(self, version: int, snapshot: tuple) -> None:
        try:
            image = render_mesh_image(*snapshot)
            self._render_results.put((version, image))
        except Exception as error:
            self._render_results.put((version, error))

    def _poll_full_render(self) -> None:
        try:
            while True:
                version, result = self._render_results.get_nowait()
                if version != self._render_version:
                    continue
                self._full_rendering = False
                if isinstance(result, Exception):
                    self._emit_status("error")
                    continue
                self._show_image(result)
                self._emit_status("full")
        except queue.Empty:
            pass
        if self.winfo_exists():
            self.after(100, self._poll_full_render)

    def render(self, *, detail: bool = False) -> None:
        triangles = self._detail_triangles if detail and self._detail_triangles is not None else self._triangles
        if triangles is None:
            return
        image = render_mesh_image(
            triangles, max(2, self.canvas.winfo_width()), max(2, self.canvas.winfo_height()),
            self.pitch, self.yaw, self.zoom, self.pan_x, self.pan_y,
        )
        self._show_image(image)

    def _show_image(self, image: Image.Image) -> None:
        self._photo = ImageTk.PhotoImage(image)
        self.canvas.delete("all")
        self.canvas.create_image(0, 0, image=self._photo, anchor="nw")


def render_mesh_image(
    triangles: np.ndarray, width: int, height: int, pitch_degrees: float,
    yaw_degrees: float, zoom: float, pan_x: float, pan_y: float,
) -> Image.Image:
    """Render a mesh snapshot without touching Tk; safe for a worker thread."""
    pitch, yaw = math.radians(pitch_degrees), math.radians(yaw_degrees)
    rx = np.array(((1, 0, 0), (0, math.cos(pitch), -math.sin(pitch)), (0, math.sin(pitch), math.cos(pitch))))
    rz = np.array(((math.cos(yaw), -math.sin(yaw), 0), (math.sin(yaw), math.cos(yaw), 0), (0, 0, 1)))
    rotated = triangles @ (rx @ rz).T
    normals = np.cross(rotated[:, 1] - rotated[:, 0], rotated[:, 2] - rotated[:, 0])
    lengths = np.linalg.norm(normals, axis=1)
    to_camera = np.array((0.0, 0.0, CAMERA_DISTANCE)) - rotated.mean(axis=1)
    visible = np.einsum("ij,ij->i", normals, to_camera) > 0
    rotated, normals, lengths = rotated[visible], normals[visible], lengths[visible]
    if not len(rotated):
        return Image.new("RGB", (width, height), "#101216")
    light = np.array((-0.35, -0.45, 0.82))
    intensity = np.clip((normals @ light) / np.maximum(lengths, 1e-9), 0, 1)
    intensity = 0.28 + intensity * 0.72
    pixels = project_vertices(rotated, width, height, zoom, pan_x, pan_y)
    order = np.argsort(rotated[:, :, 2].mean(axis=1))
    image = Image.new("RGB", (width, height), "#101216")
    draw = ImageDraw.Draw(image)
    for index in order:
        shade = int(105 + intensity[index] * 135)
        color = (shade, min(248, shade + 5), min(255, shade + 12))
        draw.polygon([tuple(point) for point in pixels[index]], fill=color)
    return image
