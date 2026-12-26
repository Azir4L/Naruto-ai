import io
p = "pos_live.py"
s = io.open(p, encoding="utf-8").read()
i = s.find('"hself": round(height_of(s), 4),')
print(s[i-60:i+700])
