import io
p = "pos_live.py"
s = io.open(p, encoding="utf-8").read()
i = s.find('"hself": round(height_of(s), 4),')
j = s.find('"hself": round(height_of(s), 4),', i+10)
print("=== early return ===")
print(s[i-500:i+200])
print("=== main return ===")
print(s[j-200:j+800])
