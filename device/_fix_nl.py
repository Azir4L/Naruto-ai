import io

p = "nrtclass.c"
s = io.open(p, encoding="utf-8").read()
NL = "\n"
BS = chr(92)

# heredoc 里 \\n 被展开成真实换行，把所有 printf 里的裸换行修回转义序列。
# 做法：把 printf("...") / NRT_LOGE("...") 里的字面量换行替换成 \n 两个字符。
out = []
i = 0
n = len(s)
fixed = 0
while i < n:
    out.append(s[i])
    if s[i] == '"':
        # 进入字符串字面量
        i += 1
        while i < n and s[i] != '"':
            if s[i] == "\n":
                out.append(BS + "n")
                fixed += 1
            elif s[i] == BS and i + 1 < n:
                out.append(s[i])
                i += 1
                out.append(s[i])
            else:
                out.append(s[i])
            i += 1
        if i < n:
            out.append('"')
    i += 1

s2 = "".join(out)
io.open(p, "w", encoding="utf-8", newline=NL).write(s2)
print("fixed literal newlines in strings:", fixed)
