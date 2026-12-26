import nrtread as NR, htable as HT, pos_live as PL
rd = NR.open_reader()
print("pid", rd.pid())
print("hp", HT.read_pair())
print("pos", PL.read())
