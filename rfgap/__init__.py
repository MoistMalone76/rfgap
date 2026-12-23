"""rfgap - RF coverage and terrain gap analysis.

An antenna base, an air or ground target, and the terrain gaps between
them, for HF, VHF and UHF.  Separate application that reuses parts of
adsim (C:\\Projects\\Radar\\adsim); see PLAN.md for what and why.
"""

from .diffraction import (  # noqa: F401
    K_STANDARD,
    DiffractionResult,
    EdgeHit,
    Profile,
    diffraction_loss_db,
    earth_bulge_m,
    fresnel_v,
    knife_edge_loss_db,
    wavelength_m,
)
from .link import (  # noqa: F401
    LinkResult,
    RadioLink,
    Target,
    analyse_link,
    profile_for_target,
)
from .dem import Ground, default_dem_dir  # noqa: F401
from .surface import (  # noqa: F401
    HeightRaster,
    load_height_npz,
    merge_surface,
    rasterize_polygons,
    save_height_npz,
)
from .antenna import AntennaPattern  # noqa: F401
from .clutter import (  # noqa: F401
    in_frequency_range,
    p2108_terrestrial_loss_db,
    p2109_entry_loss_db,
    q_inverse,
)
from .coverage import CoverageResult, build_coverage  # noqa: F401
from .gaps import (  # noqa: F401
    gap_component_polygons,
    gap_components_to_geojson,
    gap_polygons,
    gaps_to_geojson,
)
from .report import (coverage_report_html, find_browser,  # noqa: F401
                     write_coverage_excel, write_coverage_pdf,
                     write_coverage_report)
from .calibration import (  # noqa: F401
    Calibration,
    fit_offset,
    fit_offset_slope,
    load_measurements,
)
from .vegetation import Vegetation, woodland_defaults  # noqa: F401

__version__ = "0.1.0"
