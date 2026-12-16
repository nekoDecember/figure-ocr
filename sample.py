import pymupdf as pdf

def sample():
    doc=pdf.open()
    page=doc.new_page(width=600,height=780)
    page.insert_text((55,62),'Quarterly report',fontsize=24)
    for i in range(4):
        page.insert_text((55,98+i*17),'This report provides a comparison of sales by region over six business quarters.')
    for i in range(6):
        y=480-i*50
        page.draw_line((95,y),(522,y),color=(.8,.8,.8))
        page.insert_text((62,y+4),str(i*20))
        page.insert_text((90+i*85,500),f'Q{i+1}')
    for i,(series,color) in enumerate([([10,27,50,35,68,96],(.1,.35,.8)),([55,48,64,77,40,34],(.9,.3,.1))]):
        page.draw_polyline([(95+j*85,480-v*2.5) for j,v in enumerate(series)],color=color,width=3)
        page.draw_line((190+i*110,204),(220+i*110,204),color=color,width=3)
        page.insert_text((230+i*110,208),['North','South'][i])
    page.insert_text((145,530),'Figure 1. Regional sales trends, thousands of units')
    for i in range(6):
        page.insert_text((55,580+i*17),'Sales in the northern region rose during the final quarter of the reporting period.')
    return doc.tobytes()

if __name__=='__main__':
    import sys
    sys.stdout.buffer.write(sample())
