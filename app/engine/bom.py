"""
Bill of material for one finished package (the parts needed to build it,
not the product that goes inside).

Quantities come straight from the Solution so the BOM can never disagree with
the cost/unit shown in the results:
    box + lid + dividers X + dividers Y + layer pads == solution.total_material_cost
"""

from dataclasses import dataclass

from app.engine.optimizer import Solution


@dataclass
class BomLine:
    component: str       # "Box", "Lid", "Divider X", "Divider Y", "Layer pad"
    item_code: str
    revision: str        # "" for materials without revisions (lids)
    description: str
    qty: int
    unit_price: float
    note: str = ""       # e.g. dimensions / axis

    @property
    def line_total(self) -> float:
        return self.qty * self.unit_price


def build_bom(sol: Solution) -> list[BomLine]:
    box = sol.box
    lines = [BomLine(
        "Box", box.item_code, box.revision, box.description or "", 1,
        box.material_cost,
        f"{box.length:.0f} × {box.width:.0f} × {box.height:.0f} mm")]

    lid = box.active_lid
    if lid is not None:
        lines.append(BomLine("Lid", lid.item_code, "", lid.description or "", 1,
                             lid.material_cost))

    for label, div, qty in (("Divider X", sol.div_x, sol.n_div_x),
                            ("Divider Y", sol.div_y, sol.n_div_y)):
        lines.append(BomLine(
            label, div.item_code, div.revision, div.description or "", qty,
            div.material_cost,
            f"{div.length:.0f} mm long, step {div.step_interval:g} mm"))

    pad = sol.layer_pad
    if pad is not None and sol.pad_count > 0:
        size = (f"{pad.length:.0f} × {pad.width:.0f} × {pad.thickness:g} mm"
                if pad.length and pad.width else f"{pad.thickness:g} mm thick")
        lines.append(BomLine("Layer pad", pad.item_code, pad.revision,
                             pad.description or "", sol.pad_count,
                             pad.material_cost, size))
    return lines


def bom_total(lines: list[BomLine]) -> float:
    return sum(l.line_total for l in lines)
