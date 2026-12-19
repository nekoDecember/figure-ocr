from recognition import recognize, read_image, Image
from PIL import ImageFont, ImageDraw
target='売上報告 2025年\n東京 1200万円\n大阪 980万円'
for size in (12,24):
    for height in (85,140):
        im=Image.new('RGB',(540,height),'white')
        ImageDraw.Draw(im).text((4,4),target,font=ImageFont.truetype('/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc',size,index=0),fill='black',spacing=2)
        for angle in (0,90):
            page=im.rotate(angle,expand=True)
            before=read_image(page,3)[0]
            after,meta=recognize(page)
            print(size,height,angle,repr(before),repr(after),meta)
