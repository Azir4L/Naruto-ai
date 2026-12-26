import nrtread, htable, pos_live, nrtnet
r = nrtread.open_reader()
print("pid", r.pid())
print("hp", htable.read_pair())
import autoplay as AP
AP.yield_panel(2400)
print("yielded")
