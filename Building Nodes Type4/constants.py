"""Centralized constants for Building Nodes Type4.

All tolerance values and limits used across modules are defined here
to avoid magic numbers scattered throughout the codebase.
"""


class Tolerance:
    """Geometric tolerance constants."""
    # General length zero-threshold (1mm)
    LENGTH_EPS = 0.001
    # Scalable width zero-threshold
    SCALE_EPS = 0.0001
    # Vertical face normal tolerance (~87 degrees)
    VERTICAL_DOT = 0.05
    # Coplanar normal dot product threshold (~11 degrees)
    COPLANAR_DOT = 0.98
    # Roof flat surface classification threshold
    ROOF_FLAT_DOT = 0.95
    # Z-axis direction tolerance (~45 degrees)
    Z_AXIS_TOL = 0.3
    # Coplanar face angle tolerance (~10 degrees)
    COPLANAR_ANGLE = 0.17
    # UV normal perpendicular threshold
    UV_PERP_DOT = 0.99


class Limits:
    """Algorithmic limits."""
    # Maximum fill loop iterations
    FILL_MAX_ITER = 10000
    # REPEAT mode extension count
    REPEAT_EXTEND = 1000
    # Grid dimension (CentredMeshGrid)
    GRID_SIZE = 100
    # Grid center offset
    GRID_CENTER = 50
