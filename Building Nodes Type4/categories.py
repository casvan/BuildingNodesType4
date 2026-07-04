from enum import Enum, auto


class Categories(Enum):
    BUILDING = auto()
    FACADE = auto()
    FLOOR = auto()
    PANEL = auto()
    ROOF = auto()
    SLOPE = auto()
    EDGE = auto()
    UTILS = auto()

    @property
    def color(self):
        colors = {
            Categories.PANEL: (0.3, 0.45, 0.5),
            Categories.FLOOR: (0.25, 0.25, 0.4),
            Categories.FACADE: (0.4, 0.25, 0.4),
            Categories.BUILDING: (0.3, 0.15, 0.15),
            Categories.ROOF: (0.55, 0.25, 0.05),
            Categories.SLOPE: (0.50, 0.40, 0.20),
            Categories.EDGE: (0.10, 0.28, 0.20),
            Categories.UTILS: (0.3, 0.3, 0.3),
        }
        return colors.get(self)
