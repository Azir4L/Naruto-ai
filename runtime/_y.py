import urllib.request
print(urllib.request.urlopen("http://127.0.0.1:8770/api/yield?secs=1800", timeout=10).read().decode())
