"""Isolated command-line worker for final STL generation."""

from __future__ import annotations

import json
import os
import shutil
import signal
import sys
import time
import traceback
from pathlib import Path

from .stl_job import StlJob, v7_config
from .stl_validation import validate_stl


def emit(kind: str, **payload: object) -> None:
    print(json.dumps({"type": kind, **payload}, ensure_ascii=False), flush=True)


def run_job(job_path: str) -> int:
    import dem_to_hollow_stl_v7 as v7

    job_file = Path(job_path).resolve()
    job = StlJob.from_json(json.loads(job_file.read_text(encoding="utf-8")))
    final = Path(job.output_stl).resolve()
    final.parent.mkdir(parents=True, exist_ok=True)
    report = final.with_suffix(".json")
    error_report = final.with_suffix(".error.json")
    temporary = final.with_name(f".{final.stem}.{os.getpid()}.part.stl")
    report_temporary = report.with_suffix(f".json.tmp-{os.getpid()}")
    temporary_report = temporary.with_name(f"{temporary.stem}_v7_report")
    temporary_insert = temporary.with_name(f"{temporary.stem}_logo_insert.stl")
    final_insert = final.with_name(f"{final.stem}_logo_insert.stl")
    def cleanup(*_args: object) -> None:
        temporary.unlink(missing_ok=True)
        temporary_insert.unlink(missing_ok=True)
        final_insert.unlink(missing_ok=True)
        report_temporary.unlink(missing_ok=True)
        if temporary_report.is_dir():
            shutil.rmtree(temporary_report)

    signal.signal(signal.SIGTERM, lambda *_args: (cleanup(), sys.exit(143)))
    signal.signal(signal.SIGINT, lambda *_args: (cleanup(), sys.exit(130)))
    worker_job = StlJob(**{**job.to_json(), "output_stl": str(temporary)})
    started = time.perf_counter()
    try:
        emit("progress", value=0.05, message="Preparing terrain")
        result = v7.build_solid_dem_stl(v7_config(worker_job))
        emit("progress", value=0.92, message="Validating STL")
        validation = validate_stl(temporary, (job.model_size_mm, job.height_mm))
        if not validation["valid"]:
            raise ValueError(f"Generated STL failed validation: {validation}")
        emit("progress", value=0.97, message="Finalizing STL")
        payload = dict(
            output=str(final),
            triangle_count=result.get("triangle_count"),
            bytes=temporary.stat().st_size,
            elapsed_seconds=time.perf_counter() - started,
            validation=validation,
            settings={
                "mesh_quality": job.mesh_quality,
                "base_thickness_mm": job.base_thickness_mm,
                "nozzle_diameter_mm": job.nozzle_diameter_mm,
                "relief_height_mm": job.relief_height_mm,
            },
        )
        # The v7 core writes the optional insert beside its temporary terrain
        # STL. Promote it together with the terrain file so users receive two
        # visible deliverables instead of a hidden .part_* file.
        generated_insert = result.get("logo", {}).get("insert_stl") if result.get("logo") else None
        if generated_insert:
            generated_insert_path = Path(generated_insert)
            if generated_insert_path.exists():
                os.replace(generated_insert_path, final_insert)
                payload["logo_insert"] = str(final_insert)
        from .selection_shapes import source_info
        selection = source_info(job.input_dem)
        selection["rotation_convention"] = "clockwise_from_local_north"
        report_payload = {
            "format": "Lunar DEM Cropper STL report",
            "version": 1,
            "created_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "input_dem": str(Path(job.input_dem).resolve()),
            "output_stl": str(final),
            "job": job.to_json(),
            "selection": selection,
            **payload,
        }
        report_temporary.write_text(
            json.dumps(report_payload, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        os.replace(temporary, final)
        os.replace(report_temporary, report)
        error_report.unlink(missing_ok=True)
        if temporary_report.is_dir():
            shutil.rmtree(temporary_report)
        payload["report"] = str(report)
        emit("result", **payload)
        return 0
    except Exception as error:
        cleanup()
        diagnostic = {
            "format": "Lunar DEM Cropper error report",
            "version": 1,
            "created_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "input_dem": str(Path(job.input_dem).resolve()),
            "requested_output_stl": str(final),
            "job": job.to_json(),
            "error_type": type(error).__name__,
            "message": str(error),
            "traceback": traceback.format_exc(),
        }
        diagnostic_temporary = error_report.with_suffix(f".error.json.tmp-{os.getpid()}")
        diagnostic_path = None
        try:
            diagnostic_temporary.write_text(
                json.dumps(diagnostic, indent=2, ensure_ascii=False), encoding="utf-8"
            )
            os.replace(diagnostic_temporary, error_report)
            diagnostic_path = str(error_report)
        except OSError:
            diagnostic_temporary.unlink(missing_ok=True)
        emit("error", message=str(error), diagnostic=diagnostic_path)
        return 1


def main() -> None:
    raise SystemExit(run_job(sys.argv[1]))


if __name__ == "__main__":
    main()
