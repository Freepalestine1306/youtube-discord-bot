import io,os,random
from PIL import Image
import fan_bot as f, fan_games as g
from guess_image import render_guess
key=os.environ["YOUTUBE_API_KEY"]
vids=f.get_all_videos(key,f.get_channel(key,"UCMB0rNB-cWiAVPh0nRmGwFQ")["uploads"])
sheet=Image.new("RGB",(1240,1240),"white");used=[];n=0
for i in range(9):
    p=g.make_puzzle(vids,used,f"p{i}");used.append(p[0]["id"])
    t=g.get_thumbnail(p[0]["id"]);im=Image.open(io.BytesIO(t))
    print(i,p[0]["id"],im.size,"|",p[1],"->",p[1][p[2]])
    c=Image.open(io.BytesIO(render_guess(t,random.Random(f"p{i}")))).resize((400,269));sheet.paste(c,(10+(i%3)*410,10+(i//3)*410))
    im.thumbnail((400,120));sheet.paste(im,(10+(i%3)*410,285+(i//3)*410))
sheet.save("preview.jpg",quality=85)
