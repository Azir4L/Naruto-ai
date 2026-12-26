import io
p = "_mono.py"
s = io.open(p, encoding="utf-8").read()
s = s.replace("            out = net(X[j])", "            out = net(X[j])[0]")
s = s.replace("                    l = lossf(net(X[j]), Y[j])", "                    l = lossf(net(X[j])[0], Y[j])")
s = s.replace("        pred = net(torch.from_numpy(X)).argmax(1).numpy()", "        pred = net(torch.from_numpy(X))[0].argmax(1).numpy()")
s = s.replace("                pva = net(torch.from_numpy(Sva).float()).argmax(1).numpy()", "                pva = net(torch.from_numpy(Sva).float())[0].argmax(1).numpy()")
io.open(p, "w", encoding="utf-8", newline="\n").write(s)
print("patched", s.count("[0]"))
