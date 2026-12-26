import autoplay as AP
me=(0.0,-1.7137,-1.7137)
ex = AP.Expert.__new__(AP.Expert)
print("dir_toward E", AP.Expert.dir_toward(ex, me, (2.0,-1.7137,-1.7137)))
print("dir_toward W", AP.Expert.dir_toward(ex, me, (-2.0,-1.7137,-1.7137)))
print("dir_toward N", AP.Expert.dir_toward(ex, me, (0.0,-0.7137,-0.7137)))
print("dir_toward overlap", AP.Expert.dir_toward(ex, me, (0.0,-1.7137,-1.7137)))
print("side+1 of E ->", AP.Expert.dir_toward(ex, me, (2.0,-1.7137,-1.7137), side_offset=1))
