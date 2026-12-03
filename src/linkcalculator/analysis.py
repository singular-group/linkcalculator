"""Line-of-sight and Fresnel-zone analysis over a surface profile."""

from __future__ import annotations

from dataclasses import dataclass, field

from .geo import earth_bulge_m, fresnel_radius_m, fspl_db


@dataclass
class Sample:
    dist_m: float
    lat: float
    lon: float
    surface_m: float | None
    bulge_m: float = 0.0
    los_m: float = 0.0
    clearance_m: float | None = None  # LOS height - (surface + bulge)
    fresnel_r_m: float = 0.0
    fresnel_ratio: float | None = None  # clearance / F1 radius (>= 0.6 is the usual criterion)

    @property
    def blocks_los(self) -> bool:
        return self.clearance_m is not None and self.clearance_m < 0


@dataclass
class LinkResult:
    distance_m: float
    h1_abs_m: float
    h2_abs_m: float
    k_factor: float
    freq_hz: float
    fresnel_fraction: float
    samples: list[Sample]
    missing: int = 0
    obstructions: list[tuple[float, float, float]] = field(default_factory=list)  # (from_m, to_m, max_depth_m)
    worst: Sample | None = None  # min clearance
    worst_fresnel: Sample | None = None  # min fresnel ratio

    @property
    def los_clear(self) -> bool:
        return not self.obstructions

    @property
    def fresnel_clear(self) -> bool:
        w = self.worst_fresnel
        return w is None or (w.fresnel_ratio is not None and w.fresnel_ratio >= self.fresnel_fraction)

    @property
    def raise_for_los_m(self) -> float:
        """Metres to add to *both* antennas so that the line of sight clears."""
        return max(0.0, -self.worst.clearance_m) if self.worst else 0.0

    @property
    def raise_for_fresnel_m(self) -> float:
        """Metres to add to both antennas so that ``fresnel_fraction`` of F1 is clear."""
        need = [self.fresnel_fraction * s.fresnel_r_m - s.clearance_m
                for s in self.samples[1:-1] if s.clearance_m is not None]
        return max([0.0] + need)

    @property
    def fspl_db(self) -> float:
        return fspl_db(self.distance_m, self.freq_hz)


def analyse(profile: list[tuple[float, float, float, float | None]], h1_abs_m: float, h2_abs_m: float,
            freq_hz: float, k_factor: float = 4 / 3, fresnel_fraction: float = 0.6) -> LinkResult:
    """Analyse a profile of ``(dist_m, lat, lon, surface_m)`` with antennas at absolute heights."""
    total = profile[-1][0]
    samples: list[Sample] = []
    for d, lat, lon, surf in profile:
        d2 = total - d
        s = Sample(d, lat, lon, surf)
        s.bulge_m = earth_bulge_m(d, d2, k_factor)
        s.los_m = h1_abs_m + (h2_abs_m - h1_abs_m) * (d / total if total else 0)
        s.fresnel_r_m = fresnel_radius_m(d, d2, freq_hz)
        if surf is not None:
            s.clearance_m = s.los_m - (surf + s.bulge_m)
            if s.fresnel_r_m > 0:
                s.fresnel_ratio = s.clearance_m / s.fresnel_r_m
        samples.append(s)

    res = LinkResult(total, h1_abs_m, h2_abs_m, k_factor, freq_hz, fresnel_fraction, samples)
    interior = samples[1:-1]  # endpoints are the antennas themselves
    res.missing = sum(1 for s in interior if s.surface_m is None)
    known = [s for s in interior if s.clearance_m is not None]
    if known:
        res.worst = min(known, key=lambda s: s.clearance_m)
        with_ratio = [s for s in known if s.fresnel_ratio is not None]
        if with_ratio:
            res.worst_fresnel = min(with_ratio, key=lambda s: s.fresnel_ratio)

    current: list[float] | None = None  # [from, to, depth]
    for s in interior:
        if s.blocks_los:
            if current is None:
                current = [s.dist_m, s.dist_m, -s.clearance_m]
            else:
                current[1] = s.dist_m
                current[2] = max(current[2], -s.clearance_m)
        elif current is not None:
            res.obstructions.append(tuple(current))
            current = None
    if current is not None:
        res.obstructions.append(tuple(current))
    return res
