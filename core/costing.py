"""DECIDE layer — pure, deterministic costing rules.

No model ever touches anything in this file. Weight, material cost, machine
time, margin and lead time are arithmetic: a rule gets them right every time,
a language model gets them right most of the time. "Most of the time" is not
acceptable for a number printed on a quote.

Every function is pure (inputs -> outputs) so it can be unit-tested and every
rupee on a quote can be traced back to a formula and a config value.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, asdict

LASER_BED_MM = (3000, 1500)        # Machine limit: laser bed L x W  [ASSUMED]
PRESS_BRAKE_MAX_MM = 2500          # Longest bend the press brake can make [ASSUMED]
MAX_BENDS_IN_SCOPE = 8             # More bends = complex part, outside scope -> human
QTY_RANGE = (10, 20000)            # Scope: batch sizes this tool is allowed to quote
HITS_PER_HOUR = 300                # Press-brake strokes per hour [ASSUMED]
PIERCE_SECONDS = 2.0               # Laser pierce time per hole [ASSUMED]


@dataclass
class PartSpec:
    material: str          # material code, e.g. MS-CRCA
    thickness_mm: float
    length_mm: float       # flat blank length
    width_mm: float        # flat blank width
    bends: int
    holes: int
    finish: str            # "Powder coat" | "Zinc plating" | "None"
    qty: int
    cut_length_m: float | None = None   # internal + external cut; estimated if None

    def estimated_cut_m(self) -> float:
        if self.cut_length_m and self.cut_length_m > 0:
            return float(self.cut_length_m)
        perimeter = 2 * (self.length_mm + self.width_mm) / 1000.0
        holes = self.holes * math.pi * 10 / 1000.0      # assume Ø10 holes
        return round(perimeter + holes, 3)

    def pierces(self) -> int:
        return 1 + int(self.holes)


@dataclass
class CostBreakdown:
    blank_kg: float
    gross_kg: float
    material: float
    laser: float
    bending: float
    finish: float
    setup_per_pc: float
    factory_cost: float
    overhead: float
    packing: float
    unit_cost: float
    unit_price: float
    margin_pct: float
    total: float
    total_usd: float
    cut_m: float
    laser_hrs: float
    brake_hrs: float

    def as_dict(self) -> dict:
        return {k: (round(v, 4) if isinstance(v, float) else v) for k, v in asdict(self).items()}


def blank_weight_kg(spec: PartSpec, density_kg_m3: float) -> float:
    """Weight = L x W x t x density (flat blank, before nesting loss)."""
    vol_m3 = (spec.length_mm / 1000) * (spec.width_mm / 1000) * (spec.thickness_mm / 1000)
    return vol_m3 * density_kg_m3


def laser_speed_m_per_min(thickness_mm: float, cut_mult: float) -> float:
    """Simple speed model: thinner = faster. 8/t m/min, floor 0.8, slowed by material factor."""
    return max(0.8, 8.0 / max(thickness_mm, 0.5)) / cut_mult


def cost_part(spec: PartSpec, mat: dict, cfg: dict, margin_pct: float | None = None) -> CostBreakdown:
    """Full cost build-up for ONE part. All rates come from `mat` and `cfg` (the
    owner-signed config), never from user input on the costing screen.

    unit_cost  = (material + laser + bending + finish + setup/qty) x (1 + overhead%) + packing
    unit_price = unit_cost x (1 + margin%)          (margin expressed as markup on cost)
    """
    m = float(cfg["margin_target_pct"]) if margin_pct is None else float(margin_pct)
    scrap = float(cfg["scrap_pct"]) / 100.0

    blank = blank_weight_kg(spec, float(mat["density"]))
    gross = blank * (1 + scrap)
    material = gross * float(mat["rate_per_kg"])

    cut_m = spec.estimated_cut_m()
    laser = (cut_m * float(cfg["laser_rate_per_m_mm"]) * spec.thickness_mm * float(mat["cut_mult"])
             + spec.pierces() * float(cfg["pierce_rate"]))
    bending = spec.bends * float(cfg["bend_rate"])

    area_m2 = 2 * (spec.length_mm / 1000) * (spec.width_mm / 1000)  # both faces
    if spec.finish == "Powder coat":
        finish = area_m2 * float(cfg["powder_rate_m2"])
    elif spec.finish == "Zinc plating":
        finish = gross * float(cfg["zinc_rate_kg"])
    else:
        finish = 0.0

    setup_per_pc = float(cfg["setup_per_batch"]) / max(spec.qty, 1)
    factory = material + laser + bending + finish + setup_per_pc
    overhead = factory * float(cfg["overhead_pct"]) / 100.0
    packing = (factory + overhead) * float(cfg["packing_pct"]) / 100.0
    unit_cost = factory + overhead + packing
    unit_price = unit_cost * (1 + m / 100.0)
    total = unit_price * spec.qty

    speed = laser_speed_m_per_min(spec.thickness_mm, float(mat["cut_mult"]))
    laser_hrs = spec.qty * (cut_m / speed / 60 + spec.pierces() * PIERCE_SECONDS / 3600) + 0.5
    brake_hrs = (spec.qty * spec.bends / HITS_PER_HOUR + 0.5 * spec.bends) if spec.bends else 0.0

    return CostBreakdown(
        blank_kg=blank, gross_kg=gross, material=material, laser=laser, bending=bending,
        finish=finish, setup_per_pc=setup_per_pc, factory_cost=factory, overhead=overhead,
        packing=packing, unit_cost=unit_cost, unit_price=unit_price, margin_pct=m,
        total=total, total_usd=total / float(cfg["usd_inr"]), cut_m=cut_m,
        laser_hrs=laser_hrs, brake_hrs=brake_hrs,
    )


def margin_of(unit_price: float, unit_cost: float) -> float:
    """Markup on cost, %. The margin floor guard checks THIS, recomputed from scratch."""
    if unit_cost <= 0:
        return -100.0
    return (unit_price / unit_cost - 1) * 100.0


def earliest_lead_days(laser_hrs: float, brake_hrs: float, shop_load: list[dict], finish: str) -> dict:
    """Capacity check against the shop schedule.

    shop_load: rows {week_idx, machine, capacity_hrs, booked_hrs}. Allocates the
    job's hours into the first weeks with spare capacity on each machine.
    earliest = (last week needed on either machine + 1) x 7 days
               + 2 days bend-after-cut buffer + finishing days + 2 days QC/pack
    """
    def weeks_needed(machine: str, hrs: float) -> int | None:
        if hrs <= 0:
            return 0
        rows = sorted([r for r in shop_load if r["machine"] == machine], key=lambda r: r["week_idx"])
        left = hrs
        for r in rows:
            spare = max(0.0, float(r["capacity_hrs"]) - float(r["booked_hrs"]))
            left -= spare
            if left <= 1e-9:
                return int(r["week_idx"])
        return None  # does not fit in the planning horizon

    wl = weeks_needed("LASER", laser_hrs)
    wb = weeks_needed("PRESS_BRAKE", brake_hrs)
    finish_days = {"Powder coat": 3, "Zinc plating": 5}.get(finish, 0)
    if wl is None or wb is None:
        return {"earliest_days": None, "laser_week": wl, "brake_week": wb, "finish_days": finish_days,
                "reason": "Job does not fit in the 6-week shop schedule"}
    days = (max(wl, wb) + 1) * 7 + 2 + finish_days + 2
    return {"earliest_days": days, "laser_week": wl, "brake_week": wb, "finish_days": finish_days,
            "reason": f"Laser slot week {wl + 1}, press-brake slot week {wb + 1}, +2 buffer, "
                      f"+{finish_days} finishing, +2 QC/pack"}
