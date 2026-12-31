import io,os,random
from PIL import Image
import fan_bot as f, fan_games as g
from guess_image import render_guess
key=os.environ["YOUTUBE_API_KEY"]
vids=f.get_all_videos(key,f.get_channel(key,"UCMB0rNB-cWiAVPh0nRmGwFQ")["uploads"])
sheet=Image.new("RGB",(1240,1240),"white");used=[];n=0
from guess_image import is_fair
print("thumbnails skipped:",end=" ")
for i in range(9):
    skip=[]
    while True:
        p=g.make_puzzle(vids,used+skip,f"u{i}/{len(skip)}");t=g.get_thumbnail(p[0]["id"])
        if is_fair(t):break
        skip.append(p[0]["id"]);print(p[0]["name"],end="; ")
    used.append(p[0]["id"]);im=Image.open(io.BytesIO(t))
    print("\n",i,p[1],"->",p[1][p[2]])
    c=Image.open(io.BytesIO(render_guess(t,random.Random(f"u{i}")))).resize((400,269));sheet.paste(c,(10+(i%3)*410,10+(i//3)*410))
    im.thumbnail((400,120));sheet.paste(im,(10+(i%3)*410,285+(i//3)*410))
from collections import Counter
seen={}
for v in sorted(vids,key=lambda v:-v["views"]):
    if g.game_of(v["title"]):seen.setdefault(g.same_title(v["title"]),g.game_of(v["title"]))
print("usable titles:",len(seen),Counter(seen.values()))
bad=[]
for v in vids:
    if g.game_of(v["title"]) and not is_fair(g.get_thumbnail(v["id"])):bad.append(g.short_title(v["title"]))
print("unfair in the whole channel:",len(bad),"of",len(vids),bad)
sheet.save("preview.jpg",quality=85)
