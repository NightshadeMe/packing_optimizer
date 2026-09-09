from app.database.db import get_session, init_db
from app.models.models import Box, BoxLid, Divider, LayerPad

REV = "REV-A"


def seed():
    init_db()
    session = get_session()

    if session.query(Box).count() > 0:
        session.close()
        return

    # ── Lids ──────────────────────────────────────────────────────────────
    lids = [
        BoxLid(item_code="LID-A", description="Lid for BOX-A", material_cost=1.50),
        BoxLid(item_code="LID-B", description="Lid for BOX-B", material_cost=2.00),
        BoxLid(item_code="LID-C", description="Lid for BOX-C", material_cost=1.20),
    ]
    session.add_all(lids)
    session.flush()

    # ── Boxes ──────────────────────────────────────────────────────────────
    boxes = [
        Box(item_code="BOX-A", revision=REV, length=385, width=285, height=185,
            material_cost=5.00, material_weight=800,
            description="Medium standard box", lid_code="LID-A"),
        Box(item_code="BOX-B", revision=REV, length=585, width=385, height=135,
            material_cost=7.50, material_weight=1100,
            description="Large flat box", lid_code="LID-B"),
        Box(item_code="BOX-C", revision=REV, length=285, width=285, height=285,
            material_cost=4.50, material_weight=700,
            description="Small cube box", lid_code="LID-C"),
    ]

    # ── X-Axis Dividers ────────────────────────────────────────────────────
    x_dividers = [
        Divider(item_code="DIV-X-S1", revision=REV, axis="X", length=260,
                step_interval=20, end_step_length=12, slot_width=3,
                total_height=56, slot_direction="top", slot_depth=28, base_height=28,
                material_cost=1.50, material_weight=120,
                description="Small X 20mm step 56mm height"),
        Divider(item_code="DIV-X-S2", revision=REV, axis="X", length=260,
                step_interval=26, end_step_length=17.5, slot_width=3,
                total_height=102, slot_direction="top", slot_depth=56, base_height=46,
                material_cost=2.00, material_weight=180,
                description="Small X 26mm step 102mm height"),
        Divider(item_code="DIV-X-S3", revision=REV, axis="X", length=260,
                step_interval=35, end_step_length=20, slot_width=3,
                total_height=150, slot_direction="top", slot_depth=80, base_height=70,
                material_cost=2.50, material_weight=230,
                description="Small X 35mm step 150mm height"),
        Divider(item_code="DIV-X-M1", revision=REV, axis="X", length=360,
                step_interval=20, end_step_length=12, slot_width=3,
                total_height=56, slot_direction="top", slot_depth=28, base_height=28,
                material_cost=2.00, material_weight=160,
                description="Medium X 20mm step 56mm height"),
        Divider(item_code="DIV-X-M2", revision=REV, axis="X", length=360,
                step_interval=26, end_step_length=17.5, slot_width=3,
                total_height=102, slot_direction="top", slot_depth=56, base_height=46,
                material_cost=2.50, material_weight=220,
                description="Medium X 26mm step 102mm height"),
        Divider(item_code="DIV-X-M3", revision=REV, axis="X", length=360,
                step_interval=35, end_step_length=20, slot_width=3,
                total_height=150, slot_direction="top", slot_depth=80, base_height=70,
                material_cost=3.00, material_weight=290,
                description="Medium X 35mm step 150mm height"),
        Divider(item_code="DIV-X-L1", revision=REV, axis="X", length=502,
                step_interval=26, end_step_length=17.5, slot_width=3,
                total_height=102, slot_direction="top", slot_depth=56, base_height=46,
                material_cost=3.50, material_weight=320,
                description="Large X 26mm step 102mm height"),
        Divider(item_code="DIV-X-L2", revision=REV, axis="X", length=502,
                step_interval=35, end_step_length=20, slot_width=3,
                total_height=150, slot_direction="top", slot_depth=80, base_height=70,
                material_cost=4.00, material_weight=400,
                description="Large X 35mm step 150mm height"),
        Divider(item_code="DIV-X-L3", revision=REV, axis="X", length=502,
                step_interval=20, end_step_length=12, slot_width=3,
                total_height=56, slot_direction="top", slot_depth=28, base_height=28,
                material_cost=3.00, material_weight=260,
                description="Large X 20mm step 56mm height"),
    ]

    # ── Box-height-matched X dividers
    x_dividers += [
        # BOX-B height 135mm matching (1 layer)
        Divider(item_code='DIV-X-B1', revision=REV, axis='X', length=360,
                step_interval=26, end_step_length=17.5, slot_width=3,
                total_height=130, slot_direction='top', slot_depth=80, base_height=50,
                material_cost=4.50, material_weight=380,
                description='BOX-B matched X 26mm step 130mm height'),
        Divider(item_code='DIV-X-B2', revision=REV, axis='X', length=502,
                step_interval=26, end_step_length=17.5, slot_width=3,
                total_height=130, slot_direction='top', slot_depth=80, base_height=50,
                material_cost=5.50, material_weight=450,
                description='BOX-B matched X large 26mm step 130mm height'),
        # BOX-A height 185mm matching (1 layer)
        Divider(item_code='DIV-X-A1', revision=REV, axis='X', length=360,
                step_interval=26, end_step_length=17.5, slot_width=3,
                total_height=180, slot_direction='top', slot_depth=120, base_height=60,
                material_cost=5.00, material_weight=450,
                description='BOX-A matched X 26mm step 180mm height'),
        Divider(item_code='DIV-X-A2', revision=REV, axis='X', length=502,
                step_interval=26, end_step_length=17.5, slot_width=3,
                total_height=180, slot_direction='top', slot_depth=120, base_height=60,
                material_cost=6.00, material_weight=540,
                description='BOX-A matched X large 26mm step 180mm height'),
        # BOX-C height 285mm matching (1 layer) and 142mm (2 layers)
        Divider(item_code='DIV-X-C1', revision=REV, axis='X', length=260,
                step_interval=26, end_step_length=17.5, slot_width=3,
                total_height=140, slot_direction='top', slot_depth=90, base_height=50,
                material_cost=4.00, material_weight=320,
                description='BOX-C 2-layer X 26mm step 140mm height'),
        Divider(item_code='DIV-X-C2', revision=REV, axis='X', length=260,
                step_interval=26, end_step_length=17.5, slot_width=3,
                total_height=280, slot_direction='top', slot_depth=200, base_height=80,
                material_cost=6.50, material_weight=580,
                description='BOX-C 1-layer X 26mm step 280mm height'),
    ]

    # ── Y-Axis Dividers ────────────────────────────────────────────────────
    y_dividers = [
        Divider(item_code="DIV-Y-S1", revision=REV, axis="Y", length=260,
                step_interval=20, end_step_length=12, slot_width=3,
                total_height=56, slot_direction="bottom", slot_depth=28, base_height=28,
                material_cost=1.50, material_weight=120,
                description="Small Y 20mm step 56mm height"),
        Divider(item_code="DIV-Y-S2", revision=REV, axis="Y", length=260,
                step_interval=26, end_step_length=17.5, slot_width=3,
                total_height=102, slot_direction="bottom", slot_depth=46, base_height=56,
                material_cost=2.00, material_weight=180,
                description="Small Y 26mm step 102mm height"),
        Divider(item_code="DIV-Y-S3", revision=REV, axis="Y", length=260,
                step_interval=35, end_step_length=20, slot_width=3,
                total_height=150, slot_direction="bottom", slot_depth=70, base_height=80,
                material_cost=2.50, material_weight=230,
                description="Small Y 35mm step 150mm height"),
        Divider(item_code="DIV-Y-M1", revision=REV, axis="Y", length=360,
                step_interval=20, end_step_length=12, slot_width=3,
                total_height=56, slot_direction="bottom", slot_depth=28, base_height=28,
                material_cost=2.00, material_weight=160,
                description="Medium Y 20mm step 56mm height"),
        Divider(item_code="DIV-Y-M2", revision=REV, axis="Y", length=360,
                step_interval=26, end_step_length=17.5, slot_width=3,
                total_height=102, slot_direction="bottom", slot_depth=46, base_height=56,
                material_cost=2.50, material_weight=220,
                description="Medium Y 26mm step 102mm height"),
        Divider(item_code="DIV-Y-M3", revision=REV, axis="Y", length=360,
                step_interval=35, end_step_length=20, slot_width=3,
                total_height=150, slot_direction="bottom", slot_depth=70, base_height=80,
                material_cost=3.00, material_weight=290,
                description="Medium Y 35mm step 150mm height"),
        Divider(item_code="DIV-Y-L1", revision=REV, axis="Y", length=502,
                step_interval=26, end_step_length=17.5, slot_width=3,
                total_height=102, slot_direction="bottom", slot_depth=46, base_height=56,
                material_cost=3.50, material_weight=320,
                description="Large Y 26mm step 102mm height"),
        Divider(item_code="DIV-Y-L2", revision=REV, axis="Y", length=502,
                step_interval=35, end_step_length=20, slot_width=3,
                total_height=150, slot_direction="bottom", slot_depth=70, base_height=80,
                material_cost=4.00, material_weight=400,
                description="Large Y 35mm step 150mm height"),
        Divider(item_code="DIV-Y-L3", revision=REV, axis="Y", length=502,
                step_interval=20, end_step_length=12, slot_width=3,
                total_height=56, slot_direction="bottom", slot_depth=28, base_height=28,
                material_cost=3.00, material_weight=260,
                description="Large Y 20mm step 56mm height"),
    ]

    # ── Box-height-matched Y dividers
    y_dividers += [
        Divider(item_code='DIV-Y-B1', revision=REV, axis='Y', length=260,
                step_interval=26, end_step_length=17.5, slot_width=3,
                total_height=130, slot_direction='bottom', slot_depth=50, base_height=80,
                material_cost=4.50, material_weight=380,
                description='BOX-B matched Y 26mm step 130mm height'),
        Divider(item_code='DIV-Y-B2', revision=REV, axis='Y', length=360,
                step_interval=26, end_step_length=17.5, slot_width=3,
                total_height=130, slot_direction='bottom', slot_depth=50, base_height=80,
                material_cost=5.50, material_weight=450,
                description='BOX-B matched Y large 26mm step 130mm height'),
        Divider(item_code='DIV-Y-A1', revision=REV, axis='Y', length=260,
                step_interval=26, end_step_length=17.5, slot_width=3,
                total_height=180, slot_direction='bottom', slot_depth=60, base_height=120,
                material_cost=5.00, material_weight=450,
                description='BOX-A matched Y 26mm step 180mm height'),
        Divider(item_code='DIV-Y-A2', revision=REV, axis='Y', length=360,
                step_interval=26, end_step_length=17.5, slot_width=3,
                total_height=180, slot_direction='bottom', slot_depth=60, base_height=120,
                material_cost=6.00, material_weight=540,
                description='BOX-A matched Y large 26mm step 180mm height'),
        Divider(item_code='DIV-Y-C1', revision=REV, axis='Y', length=260,
                step_interval=26, end_step_length=17.5, slot_width=3,
                total_height=140, slot_direction='bottom', slot_depth=50, base_height=90,
                material_cost=4.00, material_weight=320,
                description='BOX-C 2-layer Y 26mm step 140mm height'),
        Divider(item_code='DIV-Y-C2', revision=REV, axis='Y', length=260,
                step_interval=26, end_step_length=17.5, slot_width=3,
                total_height=280, slot_direction='bottom', slot_depth=80, base_height=200,
                material_cost=6.50, material_weight=580,
                description='BOX-C 1-layer Y 26mm step 280mm height'),
    ]

    # ── Layer Pads ─────────────────────────────────────────────────────────
    # length/width added for Fix #4 (footprint-aware pad selection) — sized
    # to fit under BOX-A/BOX-C (PAD-3MM) and BOX-B (PAD-5MM) respectively,
    # with a few mm of clearance on each side.
    layer_pads = [
        LayerPad(item_code="PAD-3MM", revision=REV, thickness=3,
                 length=280, width=280,
                 material_cost=0.50, material_weight=50,
                 description="3mm foam layer pad 280x280mm"),
        LayerPad(item_code="PAD-5MM", revision=REV, thickness=5,
                 length=580, width=380,
                 material_cost=0.75, material_weight=70,
                 description="5mm foam layer pad 580x380mm"),
    ]

    session.add_all(boxes + x_dividers + y_dividers + layer_pads)
    session.commit()
    session.close()
    print("Database seeded successfully.")