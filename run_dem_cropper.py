"""Launch Lunar DEM Cropper or its isolated STL worker."""

import sys

from dem_cropper.app import main


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "--stl-worker":
        from dem_cropper.stl_worker import run_job

        raise SystemExit(run_job(sys.argv[2]))
    main()
