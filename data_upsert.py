from app.database.db import get_session
from app.models.models import Box,Divider,BoxLid,LayerPad
from openpyxl import load_workbook

wb = load_workbook("materials_template.xlsx",data_only=True)
ws = wb["Boxes"]
box_data = [row for row in ws.iter_rows(min_row=3, max_row=55, values_only=True)]
ws = wb["BoxLids"]
lid_data = [row for row in ws.iter_rows(min_row=3, max_row=6, values_only=True)]
ws = wb["Dividers"]
div_data = [row for row in ws.iter_rows(min_row=3, max_row=68, values_only=True)]
ws = wb["LayerPads"]
pad_data = [row for row in ws.iter_rows(min_row=3, max_row=32, values_only=True)]
wb.close()

session = get_session()

for row in lid_data:

    is_in_db = session.query(BoxLid).filter(BoxLid.item_code == row[0]).all()
    if not is_in_db:
        item = row[0]
        desc = row[1]
        cost = row[2]
        lid = BoxLid(item_code=item, material_cost=cost,description=desc)
        session.add(lid)

for row in box_data:

    is_in_db = session.query(Box).filter(Box.item_code == row[0]).all()
    if not is_in_db:
        item = row[0]
        length = row[1]
        width = row[2]
        height = row[3]
        cost = row[4]
        desc = row[5]
        lid_code = "" if row[6] else row[6]
        box = Box(item_code=item, revision=0, length=length, width=width,height=height,material_cost=cost,description=desc,lid_code=lid_code)
        session.add(box)

for row in div_data:

    is_in_db = session.query(Divider).filter(Divider.item_code == row[0]).all()
    if not is_in_db:
        item = row[0]
        length = row[1]
        step = row[2]
        end = row[3]
        slot_width = row[4]
        height = row[5]
        slot = row[6]
        base = row[7]
        cost = row[8]
        axis = row[9]
        desc = row[10]
        esd = row[11]
        dir = "top" if axis == "X" else "bottom"
        div = Divider(item_code=item,
                    revision=0,
                    axis=axis,
                    length=length,
                    step_interval=step,
                    end_step_length=end,
                    slot_width=slot_width,
                    total_height=height,
                    slot_direction=dir,
                    slot_depth=slot,
                    base_height=base,
                    material_cost=cost
                    ,description=desc)
        session.add(div)

for row in pad_data:

    is_in_db = session.query(LayerPad).filter(LayerPad.item_code == row[0]).all()
    if not is_in_db:
        item = row[0]
        thick = row[1]
        cost = row[2]
        desc = row[3]
        esd = row[4]
        length = row[5]
        width = row[6]

        pad = LayerPad(item_code=item,
                      revision=0,
                      thickness=thick,
                      length=length,
                      width=width,
                      material_cost=cost,
                      description=desc,
                      is_esd=esd)
        session.add(pad)


session.commit()
session.close()
