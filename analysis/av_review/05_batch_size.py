import csv,json
from collections import deque
last={}
with open('data/derived/history.csv',newline='') as f:
    r=csv.reader(f); next(r)
    for q in r: last.setdefault(q[0],deque(maxlen=64)).append([int(q[1])]+[float(v) for v in q[2:8]])
it=[{"symbol":s,"state":"READY","reason":"","pointsCount":64,"windowStartTimestamp":w[0][0],"windowEndTimestamp":w[-1][0],"timestamps":[a[0] for a in w],"features":[a[1:] for a in w]} for s,w in last.items()]
for sep in (None,(',',':')): print(len(it),len(json.dumps({"items":it},separators=sep)))
